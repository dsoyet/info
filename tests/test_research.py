import numpy as np
import pandas as pd
import pytest

from info.data import continuous
from info.evaluation import efficiency, evaluate, instrument, longest_common, summarize
from info.strategies import RULES, bollinger_reversion, donchian, seasonality, signals


def test_efficiency():
    for path, expected in [([1, 2, 4], 1), ([1, 3, 1], 0), ([2, 2, 2], np.nan)]:
        np.testing.assert_allclose(efficiency(pd.Series(path), 2).iloc[-1], expected)


def test_lagged_contract_roll_and_gap():
    dates = pd.bdate_range("2020-01-01", periods=7, name="date")
    df = pd.DataFrame(
        {
            "date": dates[[0, 1, 1, 2, 4, 5, 6]],
            "contract": list("AABBBBB"),
            "volume": [100, 1, 50, 5, 7, 9, 10],
            "close": [10, 11, 100, 101, 110, 111, 112],
        }
    )
    x = continuous(df, dates)
    np.testing.assert_allclose(
        x.price, [100, 110, 111.1, np.nan, 100, 100 * 111 / 110, 100 * 112 / 110]
    )
    assert x.roll.iloc[2]
    assert x.ret.iloc[3:5].isna().all()
    assert instrument(x, [2]).r2.iloc[3:6].isna().all()
    assert (
        signals(x.price, "momentum", {"length": 2}, dates, x.segment)
        .iloc[3:6]
        .isna()
        .all()
    )


def test_causal_signals_and_opposites():
    dates = pd.bdate_range("2018-01-01", "2024-06-30")
    p = pd.Series(100 + np.sin(np.arange(len(dates)) / 6), index=dates)
    x = pd.DataFrame({"price": p, "ret": p.pct_change(), "segment": 1})
    returns = {}
    for rule in RULES:
        s = signals(p, rule, {}, dates)
        pd.testing.assert_series_equal(
            s.iloc[:-123], signals(p.iloc[:-123], rule, {}, dates[:-123])
        )
        assert s.notna().any() and set(s.dropna()) <= {-1, 0, 1}
        returns[rule] = evaluate(x, s, []).ret
    for a, b in [("always_long", "always_short"), ("momentum", "reversal")]:
        pd.testing.assert_series_equal(returns[a], -returns[b])


def test_calendar_and_state_boundaries():
    days = pd.bdate_range("2019-12-31", "2023-01-31")
    p = pd.Series(np.arange(len(days)) + 1.0, index=days)
    s = seasonality(p, days)
    assert s.loc[:"2022"].isna().all() and s.loc["2023"].eq(1).all()
    p.loc["2021-01-08"] = np.nan
    assert seasonality(p, days).isna().all()
    assert donchian(pd.Series([1, 2, 2, 3, 3, 1]), 2).dropna().tolist() == [0, 1, 1, -1]
    assert bollinger_reversion(
        pd.Series([4, 4, 4, 6, 1, 4]), 3, 1
    ).dropna().tolist() == [0, -1, 1, 0]


def test_delay_compounding_and_risk():
    dates = pd.bdate_range("2020-02-01", periods=6)
    x = pd.DataFrame(
        {"price": 100, "ret": [np.nan, 0.5, 0.1, 0.2, 0.1, 0.4], "segment": 1},
        index=dates,
    )
    s = pd.Series([1, -1, 1, 0, 1, -1], index=dates)
    y = evaluate(x, s, [2])
    np.testing.assert_allclose(y.position, [np.nan, np.nan, 1, -1, 1, 0])
    np.testing.assert_allclose(y.nav, [np.nan, np.nan, 110, 88, 96.8, 96.8])
    np.testing.assert_allclose(y.drawdown, [np.nan, np.nan, 0, -0.2, -0.12, -0.12])
    stats = summarize(y, [2]).set_index("metric").value
    assert stats["最长回撤"] == 3
    assert stats["年化波动"] == pytest.approx(
        np.std([0.1, -0.2, 0.1, 0], ddof=1) * np.sqrt(252) * 100
    )
    z = evaluate(x, s * float("nan"), [])
    assert z.ret.isna().all() and longest_common([y, z]).empty
    assert summarize(z, []).value.isna().all()
