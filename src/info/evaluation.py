import numpy as np
import pandas as pd


def efficiency(price, n):
    path = price.diff().abs().rolling(n).sum()
    return price.diff(n).abs() / path.where(path > 0)


def instrument(x, windows):
    out = x[["price", "ret", "segment"]].copy()
    out["vol20"] = x.ret.rolling(20).std() * np.sqrt(252)
    for n in windows:
        out[f"er{n}"] = x.price.groupby(x.segment).transform(efficiency, n)
        out[f"r{n}"] = x.price.groupby(x.segment).pct_change(n, fill_method=None)
    return out


def evaluate(x, signal, windows):
    pos = signal.shift(2).where(x.segment.eq(x.segment.shift(2)) & x.ret.notna())
    out = pd.DataFrame(
        {
            "price": x.price,
            "segment": x.segment,
            "signal": signal,
            "position": pos,
            "ret": pos * x.ret,
        }
    )
    for n in windows:
        out[f"r{n}"] = (1 + out.ret).rolling(n).apply(np.prod, raw=True) - 1
    return paths(out)


def paths(out):
    r = out.ret
    groups = r.isna().cumsum()
    out["nav"] = 100 * (1 + r).groupby(groups).cumprod()
    peak = out.nav.groupby(groups).cummax().clip(lower=100)
    out["drawdown"] = out.nav / peak - 1
    pos = out.position
    changes = pos.ne(pos.shift())
    out["switch"] = changes.where(pos.notna() & pos.shift().notna()).astype(float)
    out["holding"] = (
        pos.groupby(changes.cumsum()).cumcount().add(1).where(pos.abs() == 1)
    )
    return out


def longest_common(frames):
    valid = pd.concat([x.ret for x in frames], axis=1).notna().all(axis=1)
    if not valid.any():
        return valid.index[:0]
    groups = (~valid).cumsum()
    return valid.index[valid & groups.eq(groups[valid].value_counts().idxmax())]


def summarize(x, windows):
    """Values are fractions unless otherwise specified."""
    r = x.ret.dropna()
    rows = []

    def add(name, value, sample=r, unit="%", window=1):
        dates = sample.dropna().index
        rows.append(
            {
                "metric": name,
                "value": value * (100 if unit == "%" else 1),
                "unit": unit,
                "window": window,
                "n": len(dates),
                "start": dates.min(),
                "end": dates.max(),
            }
        )

    def quantiles(series, label="", window=1, unit="%"):
        for q in (5, 50, 95):
            add(label + f"P{q}", series.quantile(q / 100), series, unit, window)

    add("均值", r.mean())
    add("日波动", r.std())
    add("年化波动", r.std() * np.sqrt(252))
    add("正收益日", r.gt(0).mean())
    quantiles(r)
    for n in windows:
        quantiles(x[f"r{n}"], "累计", n)
        if f"er{n}" in x:
            quantiles(x[f"er{n}"], "ER", n, "比值")
    if "position" in x:
        pos = x.position.dropna()
        for v, name in [(1, "多仓"), (-1, "空头"), (0, "空仓")]:
            add(name, pos.eq(v).mean())
        add("切换率", x.switch.mean(), x.switch)
        ends = x.holding.where(pos.reindex(x.index).ne(x.position.shift(-1)))
        add("平均持仓", ends.mean(), ends, "日")
        add("最长持仓", ends.max(), ends, "日")
        add("最差日", r.min())
        dd = x.drawdown
        underwater = dd.lt(0)
        add(
            "最长回撤",
            underwater.groupby((~underwater).cumsum()).sum().max()
            if len(r)
            else np.nan,
            dd,
            "日",
        )
        add("最大回撤", dd.min())
        uninterrupted = len(r) > 0 and x.ret.loc[r.index[0] : r.index[-1]].notna().all()
        add("累计收益", x.nav.loc[r.index[-1]] / 100 - 1 if uninterrupted else np.nan)
    return pd.DataFrame(rows)
