import hashlib
import json
import tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import exchange_calendars as xc
import numpy as np
import pandas as pd

now = datetime.now(timezone(timedelta(hours=8)))
RAW = Path("data/raw")


def config(snapshot=None):
    cfg = tomllib.loads(Path("research.toml").read_text())
    if not cfg["markets"] or not all(
        s.isascii() and s.isalpha() and s.isupper() for s in cfg["markets"]
    ):
        raise ValueError("Expected uppercase futures symbols")
    if snapshot:
        for field in ("start", "end"):
            cfg[field] = cfg[field] or snapshot["config"][field]
        return cfg
    cfg["end"] = cfg["end"] or str((now - timedelta(days=1)).date())
    cfg["start"] = cfg["start"] or str(
        (pd.Timestamp(cfg["end"]) - pd.DateOffset(years=10)).date()
    )
    return cfg


OUT = Path("data/processed")
METHOD = "按昨日可用成交量最大且有成交的合约（同量取代码最小），以同一合约今昨收盘计算收益。缺口后重新定基 100。"


def calendar(start, end):
    return xc.get_calendar("XSHG").sessions_in_range(start, end)


def read_raw(folder):
    frames = []
    if (folder / "daily.parquet").exists():
        return pd.read_parquet(folder / "daily.parquet")
    if (folder / "daily.csv").exists():
        return pd.read_csv(folder / "daily.csv")
    for file in sorted(folder.glob("*.jsonp")):
        rows = json.loads(file.read_bytes().split(b"var _abc=(")[1].split(b");")[0])
        if not rows:
            continue
        contract, key, _ = file.name.split(".")
        df = pd.DataFrame(rows, columns=list("dohlcv") if key == "CFFEX" else None)
        frames.append(
            df.assign(contract=contract, symbol=contract[:-4], source="Sina/" + key)
        )
    if not frames:
        raise ValueError("No contracts")
    return pd.concat(frames, ignore_index=True).rename(
        columns={
            "d": "date",
            "o": "open",
            "h": "high",
            "l": "low",
            "c": "close",
            "v": "volume",
            "p": "interest",
            "s": "settlement",
        }
    )


def continuous(df, dates):
    closes = df.pivot(index="date", columns="contract", values="close").reindex(dates)
    volume = df.pivot(index="date", columns="contract", values="volume").reindex(dates)
    choice = volume.fillna(0).idxmax(axis=1).where(volume.max(axis=1) > 0).shift()
    prev = closes.shift().stack(future_stack=True).rename("previous")
    selected = pd.DataFrame({"contract": choice}).join(
        df.set_index(["date", "contract"]).join(prev, how="left"),
        on=["date", "contract"],
    )
    r = selected.close / selected.previous - 1
    selected["roll"] = (
        choice.ne(choice.shift())
        .where(choice.notna() & choice.shift().notna())
        .astype("boolean")
    )
    # A missing interval breaks the path. Use a new base on the first observed close.
    price = 100 * (1 + r).groupby(r.isna().cumsum()).cumprod()
    base = r.isna() & closes.notna().any(axis=1)
    price.loc[base] = 100
    selected["price"] = price
    selected["ret"] = r
    selected["segment"] = r.isna().cumsum()
    return selected


def prepare():
    cfg = config()
    if not cfg["snapshot"] and not any(RAW.glob("*/complete")):
        raise FileNotFoundError("Run uv run poe fetch first")
    folder = (
        RAW / cfg["snapshot"]
        if cfg["snapshot"]
        else max(f.parent for f in RAW.glob("*/complete"))
    )
    meta = json.loads((folder / "source.json").read_text())
    cfg = config(meta)
    if not (folder / "complete").is_file():
        raise ValueError("Incomplete snapshot")
    if cfg["end"] >= meta["acquired"][:10]:
        raise ValueError("Only completed days before acquisition")
    days = calendar(cfg["start"], cfg["end"]).rename("date")
    digest = hashlib.sha256()
    for file in sorted(folder.iterdir()):
        digest.update(file.name.encode())
        digest.update(file.read_bytes())
    df = read_raw(folder)
    required = {"symbol", "contract", "volume", "date", "close", "source"}
    if required - set(df):
        raise ValueError(f"Missing columns: {required - set(df)}")
    df.date = pd.to_datetime(df.date.astype(str))
    df = df[
        df.date.between(days.min(), days.max()) & df.symbol.isin(cfg["markets"])
    ].copy()
    if "exchange" in df and (df.exchange != df.symbol.map(cfg["markets"])).any():
        raise ValueError("Exchange mismatch")
    if df[["contract", "source"]].isna().any().any():
        raise ValueError("Missing identifiers")
    df["exchange"] = df.symbol.map(cfg["markets"])
    for k in ["open", "high", "low", "close", "volume", "interest", "settlement"]:
        if k in df:
            df[k] = pd.to_numeric(df[k], errors="coerce")
    df.loc[~np.isfinite(df.volume) | df.volume.lt(0), "volume"] = np.nan
    duplicates = df.duplicated(["symbol", "contract", "date"], keep="last")
    bad = ~(df.close.gt(0) & np.isfinite(df.close))
    meta.update(
        snapshot=folder.name,
        sha256=digest.hexdigest(),
        duplicates=int(duplicates.sum()),
        invalid=int(bad.sum()),
        off_calendar=int((~df.date.isin(days)).sum()),
        method=METHOD,
        quality={},
    )
    df = df[~duplicates & df.date.isin(days)].sort_values(["date", "contract"])
    df.loc[bad.reindex(df.index), "close"] = np.nan
    frames = []
    for s, ex in cfg["markets"].items():
        part = df[df.symbol == s]
        if part.empty:
            raise ValueError(f"No data for {s}")
        x = continuous(part, days[days >= part.date.min()]).assign(
            symbol=s, exchange=ex
        )
        meta["quality"][s] = {
            "first": str(x.index.min().date()),
            "last": str(part.date.max().date()),
            "rolls": int(x.roll.sum()),
            "missing": [str(d.date()) for d in x.index[1:][x.ret.iloc[1:].isna()]],
        }
        frames.append(x)
    OUT.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUT / "daily.parquet", index=False)
    pd.concat(frames).reset_index().to_parquet(OUT / "continuous.parquet", index=False)
    meta["selection"] = {k: cfg[k] for k in ["markets", "start", "end"]}
    (OUT / "input.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf8"
    )
    print(folder, {s: len(q["missing"]) for s, q in meta["quality"].items()})
