"""Rules on a gap-free close index. Calendar seasonality accepts segmented prices."""

import numpy as np
import pandas as pd


def always_long(p):
    return pd.Series(1.0, index=p.index)


def always_short(p):
    return -always_long(p)


def random_direction(p, seed=42):
    # Calendar-day offsets make draws independent of the requested sample start.
    days = (p.index - pd.Timestamp("1900-01-01")).days
    draws = np.random.default_rng(seed).choice([-1.0, 1.0], days.max() + 1)
    return pd.Series(draws[days], index=p.index)


def momentum(p, length=20):
    return np.sign(p / p.shift(length) - 1)


def reversal(p, length=20):
    return -momentum(p, length)


def ewmac(p, fast=16, slow=64):
    def ema(n):
        return p.ewm(span=n, min_periods=n, adjust=False).mean()

    return np.sign(ema(fast) - ema(slow))


def donchian(p, length=20):
    channel = p.shift().rolling(length)
    high, low = channel.max(), channel.min()
    events = pd.Series(
        np.select([p > high, p < low], [1.0, -1.0], np.nan), index=p.index
    )
    return events.ffill().fillna(0).where(high.notna())


def bollinger_reversion(p, length=20, width=2):
    window = p.rolling(length)
    mid, band = window.mean(), width * window.std(ddof=0)
    state = 0
    signals = []
    for x, m, b in zip(p, mid, band):
        if b > 0 and x > m + b:
            state = -1
        elif b > 0 and x < m - b:
            state = 1
        elif state * (x - m) >= 0:
            state = 0
        signals.append(state)
    return pd.Series(signals, index=p.index).where(mid.notna())


def seasonality(p, calendar, years=5, minimum=3, segment=None):
    dates = p.index
    months = calendar.to_period("M")
    daily = p.reindex(calendar).pct_change(fill_method=None)
    if segment is not None:
        daily = daily.where(segment.eq(segment.shift()))
    monthly = (1 + daily).groupby(months).prod() - 1
    monthly = monthly.where(daily.notna().groupby(months).all())
    past = pd.concat([monthly.shift(12 * i) for i in range(1, years + 1)], axis=1)
    direction = np.sign(past.mean(axis=1)).where(past.count(axis=1) >= minimum)
    return pd.Series(direction.reindex(dates.to_period("M")).values, index=dates).where(
        p.notna()
    )


RULES = {
    "always_long": (always_long, "恒定做多", "始终 +1"),
    "always_short": (always_short, "恒定做空", "始终 −1"),
    "random_direction": (random_direction, "随机方向", "按日期固定等概率多空"),
    "momentum": (momentum, "时序动量", "窗口累计收益符号"),
    "reversal": (reversal, "反向时序动量", "窗口累计收益符号取反"),
    "ewmac": (ewmac, "双指数均线", "快慢递推 EMA 之差符号，慢线预热"),
    "donchian": (
        donchian,
        "唐奇安突破",
        "突破此前窗口最高或最低收盘则做多或做空，否则保持",
    ),
    "bollinger_reversion": (
        bollinger_reversion,
        "布林带回归",
        "越过均线 ± width 倍总体标准差反向入场，回到中轨退出，反向优先",
    ),
    "seasonality": (
        seasonality,
        "季节性",
        "此前 years 个自然年完整同月收益均值符号，至少 minimum 个样本，需交易日历",
    ),
}


def signals(p, rule, params, calendar, segment=None):
    fn = RULES[rule][0]
    if fn is seasonality:
        return fn(p, calendar, segment=segment, **params)
    if segment is None:
        segment = p.isna().cumsum()
    valid = p.dropna()
    if valid.empty:
        return p.copy()
    return (
        valid.groupby(segment.loc[valid.index])
        .transform(lambda x: fn(x, **params))
        .reindex(p.index)
    )
