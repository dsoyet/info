import json
import platform
import subprocess
from importlib.metadata import distributions
from inspect import signature
from pathlib import Path

import pandas as pd
from report import render

from info.data import OUT, calendar, config
from info.evaluation import evaluate, instrument, longest_common, paths, summarize
from info.strategies import signals


def run(name, rules=None):
    data = json.loads((OUT / "input.json").read_text(encoding="utf8"))
    cfg = config(data)
    if any(
        cfg[k] and cfg[k] != v
        for k, v in dict(data["selection"], snapshot=data["snapshot"]).items()
    ):
        raise ValueError("Run poe prepare for this selection")
    cfg["snapshot"] = data["snapshot"]
    daily = pd.read_parquet(OUT / "continuous.parquet").set_index("date")
    cal = calendar(cfg["start"], cfg["end"])
    for rule, (fn, _, _) in (rules or {}).items():
        defaults = {
            k: v.default
            for k, v in signature(fn).parameters.items()
            if k != "segment" and v.default is not v.empty
        }
        cfg["parameters"][rule] = defaults | cfg["parameters"].get(rule, {})
    frames = {}
    windows = cfg["windows"]
    for s, x in daily.groupby("symbol", sort=False):
        if rules:
            for rule in rules:
                signal = signals(
                    x.price, rule, cfg["parameters"].get(rule, {}), cal, x.segment
                )
                frames[s, rule] = evaluate(x, signal, windows)
        else:
            frames[s, "instrument"] = instrument(x, windows)
    metrics = []
    groups = {}

    def record(key, x, scope, periods):
        metrics.append(
            summarize(x, periods).assign(symbol=key[0], strategy=key[1], scope=scope)
        )

    for key, x in frames.items():
        record(key, x, "history", windows)
    sets = {"common": frames}
    if rules:
        for i, keys in enumerate([cfg["markets"], rules]):
            for value in keys:
                sets[value] = {k: x for k, x in frames.items() if k[i] == value}
    for scope, subset in sets.items():
        dates = longest_common(subset.values())
        aligned = {}
        for key, x in subset.items():
            a = x.loc[dates].copy()
            if rules:
                a = paths(a)
            aligned[key] = a
            record(key, a, scope, [])
        groups[scope] = aligned
    dest = Path("results") / name
    dest.mkdir(parents=True, exist_ok=True)
    stats = pd.concat(metrics, ignore_index=True)
    stats.to_parquet(dest / "metrics.parquet", index=False)
    series = pd.concat(frames, names=["symbol", "strategy", "date"]).reset_index()
    series["exchange"] = series.symbol.map(cfg["markets"])
    series.to_parquet(dest / "series.parquet", index=False)

    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()

    manifest = {
        "study": name,
        "config": cfg,
        "data": data,
        "git": git("rev-parse", "HEAD"),
        "dirty": git("status", "--porcelain"),
        "python": platform.python_version(),
        "dependencies": {d.name: d.version for d in distributions()},
        "annualization": 252,
        "ddof": 1,
        "lag": 2,
        "base": 100,
        "calendar": "XSHG",
        "comparison": "longest uninterrupted common returns; reset NAV and peak",
        "drawdown": "NAV / running peak - 1",
        "rules": {k: v[1:] for k, v in (rules or {}).items()},
    }
    (dest / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf8"
    )
    render(dest, manifest, frames, groups, stats)
    print(dest / "index.html")
