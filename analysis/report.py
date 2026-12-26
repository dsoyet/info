"""Static Markdown pages with local Plotly figures and a sortable Bokeh overview."""

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from bokeh.embed import components
from bokeh.models import ColumnDataSource, DataTable, HTMLTemplateFormatter, TableColumn
from bokeh.resources import INLINE
from markdown import markdown
from plotly.offline import get_plotlyjs


def chart(fig):
    fig.update_layout(
        template="plotly_white",
        height=410,
        margin={"t": 75, "b": 50},
    )
    return fig.to_html(full_html=False, include_plotlyjs=False)


def lines(data, title, unit, step=False):
    fig = go.Figure()
    for name, s in data.items():
        fig.add_scatter(
            x=s.index,
            y=s,
            mode="lines",
            name=name,
            line_shape="hv" if step else "linear",
            connectgaps=False,
        )
    fig.update_layout(
        title=title, yaxis_title=unit, hovermode="x unified", showlegend=True
    )
    return chart(fig)


def wide(stats):
    base = stats[stats.metric == "均值"].set_index(["symbol", "strategy"])[
        ["start", "end", "n"]
    ]
    for k in ["start", "end"]:
        base[k] = base[k].dt.strftime("%Y-%m-%d").fillna("—")
    base.columns = ["起始", "结束", "有效日"]
    values = stats.pivot(index=["symbol", "strategy"], columns="metric", values="value")
    return base.join(values).round(4)


def link(key):
    return "_".join(key) + ".html"


def overview(w):
    data = w.reset_index().rename(columns={"symbol": "品种", "strategy": "策略"})
    if data["策略"].eq("instrument").all():
        data = data.drop(columns="策略")
    data["详情"] = [link(key) for key in w.index]
    columns = [
        TableColumn(
            field="详情",
            title="详情",
            width=65,
            formatter=HTMLTemplateFormatter(template='<a href="<%= value %>">打开</a>'),
        )
    ]
    columns.extend(
        TableColumn(
            field=c,
            title=c,
            width=120 if c in ["起始", "结束"] else 165 if c == "策略" else 90,
        )
        for c in data
        if c != "详情"
    )
    table = DataTable(
        source=ColumnDataSource(data),
        columns=columns,
        index_position=None,
        autosize_mode="none",
        sizing_mode="stretch_width",
        height=min(520, 70 + len(data) * 28),
    )
    script, div = components(table)
    return INLINE.render() + div + script


def matrix(w, rules, symbols):
    fig = go.Figure()
    buttons = []
    metrics = [
        "多仓",
        "空头",
        "空仓",
        "切换率",
        "平均持仓",
        "累计收益",
        "年化波动",
        "最大回撤",
        "最长回撤",
        "正收益日",
        "最差日",
    ]
    for i, c in enumerate(metrics):
        z = w[c].unstack().reindex(index=symbols, columns=list(rules))
        unit = "日" if c in ["平均持仓", "最长回撤"] else "%"
        title = f"{c} ({unit})"
        fig.add_heatmap(
            z=z.values,
            x=[rules[k][0] for k in rules],
            y=list(symbols),
            colorscale="Teal",
            visible=i == 0,
            texttemplate="%{z:.2f}",
            colorbar_title=unit,
            xgap=2,
            ygap=2,
            hoverongaps=False,
        )
        buttons.append(
            {
                "label": title,
                "method": "update",
                "args": [{"visible": [j == i for j in range(len(metrics))]}],
            }
        )
    fig.update_layout(
        updatemenus=[{"buttons": buttons, "x": 0, "xanchor": "left", "y": 1.22}],
        plot_bgcolor="#ccc",
    )
    return chart(fig)


def details(key, x, stats, windows, strategy):
    w = wide(stats[stats.window == 1])
    summary = w.loc[key]
    yield markdown(
        " · ".join(
            f"**{k}** {v if pd.notna(v) else '不可计算'}" for k, v in summary.items()
        )
    )
    if (
        x.ret.count()
        and x.ret.loc[x.ret.first_valid_index() : x.ret.last_valid_index()].isna().any()
    ):
        yield markdown("**有效历史有中断，各段重新定基，不能连成全期累计路径。**")
    if not x.ret.count():
        yield markdown("**样本不足，无有效收益，不可比较。**")
    # Draw each index segment separately, including its own starting close.
    yield lines(
        {f"区间 {i}": v.price for i, v in x.groupby("segment") if len(v) > 1},
        "研究价格指数",
        "点",
    )
    if strategy:
        yield lines(
            {"目标方向": x.signal, "计入仓位": x.position},
            "方向与仓位",
            "单位敞口",
            True,
        )
        yield lines({"理论净值": x.nav}, "理论净值 · 各段期初 100", "点")
        yield lines({"回撤": x.drawdown * 100}, "相对历史峰值的回撤", "%")
        yield lines({"持仓长度": x.holding}, "当前方向连续持仓", "交易日")
    else:
        yield lines({"年化波动": 100 * x.vol20}, "20 日滚动波动率", "%")
        yield lines({f"{n} 日": x[f"er{n}"] for n in windows}, "Kaufman 方向效率", "ER")
    yield lines({"日收益": 100 * x.ret}, "收盘至收盘日收益", "%")
    yield chart(
        px.histogram(
            x=100 * x.ret.dropna(),
            nbins=75,
            title="日收益分布",
            labels={"x": "日收益 (%)"},
        ).update_yaxes(title="频数")
    )
    for prefix, title, scale in [("r", "重叠累计收益 (%)", 100)] + (
        [] if strategy else [("er", "方向效率 ER", 1)]
    ):
        fig = go.Figure()
        for n in windows:
            y = x[f"{prefix}{n}"].dropna() * scale
            fig.add_box(y=y, name=f"{n} 日 · n={len(y)}", boxpoints=False)
        yield chart(fig.update_layout(title=title))


def render(dest, manifest, frames, groups, stats):
    cfg = manifest["config"]
    rules = manifest["rules"]
    symbols = cfg["markets"]
    windows = cfg["windows"]
    data = manifest["data"]
    title = "策略画像" if rules else "品种画像"
    (dest / "plotly.min.js").write_text(get_plotlyjs(), encoding="utf8")
    nav = "[研究总览](index.html) · [参数与口径](index.html#methods) · [运行记录](manifest.json) · [指标数据](metrics.parquet) · [序列数据](series.parquet)"
    notes = "收益、波动、回撤、比例、切换率和日收益分位数均为 %，持仓与回撤长度为交易日。— 或 NaN 表示不可计算。"

    def page(file, label, blocks):
        header = f'<!doctype html><html lang="zh"><meta charset="utf-8"><title>{label}</title><script src="plotly.min.js"></script><body>'
        (dest / file).write_text(
            header
            + markdown(f"{nav}\n\n# {label}\n\n{notes}")
            + "\n".join(blocks)
            + "</body></html>",
            encoding="utf8",
        )

    def table(w):
        return w.rename_axis(["品种", "策略"]).to_html(
            na_rep="—", float_format=lambda v: f"{v:.4f}"
        )

    def period(group):
        dates = next(iter(group.values())).index
        return (
            f"{dates.min():%Y-%m-%d} 至 {dates.max():%Y-%m-%d} · {len(dates)} 个交易日"
            if len(dates)
            else "不可比较 · 无共同有效交易日"
        )

    def links(keys):
        return markdown(
            " · ".join(
                f"[{s} {rules[r][0] if rules else ''}]({link((s, r))})" for s, r in keys
            )
        )

    history = stats[stats.scope == "history"]
    daily = stats[stats.window == 1]
    w = wide(daily[daily.scope == "history"])
    common = groups["common"]
    aligned = wide(daily[daily.scope == "common"])
    source = "新浪财经" if "services" in data else "本地"
    blocks = [
        markdown(
            f"请求范围 {cfg['start']} 至 {cfg['end']} · {source}快照 {data['snapshot']} · {data['method']}\n\n## 全历史样本 · 点击列头排序或打开详情\n\n各行使用自身有效日，含中断的全期累计收益不可计算。"
        ),
        overview(w),
    ]
    blocks.append(markdown("## 最长共同连续区间 · " + period(common)))
    if rules:
        blocks.append(
            markdown(
                "左上角切换指标，灰格为不可计算。下方按品种或策略打开比较与组合详情。"
            )
        )
        blocks.append(matrix(aligned, rules, symbols))
        blocks.append(
            markdown(
                " · ".join(f"[比较 {k}](compare_{k}.html)" for k in [*symbols, *rules])
            )
        )
        for s in symbols:
            blocks.append(links((s, r) for r in rules))
        blocks.append(markdown("## 各自有效历史矩阵 · 区间见总览，不能直接横比"))
        blocks.append(matrix(w, rules, symbols))
        for scope, group in groups.items():
            if scope == "common":
                continue
            comp = wide(daily[daily.scope == scope])
            chart_data = {f"{s} {rules[r][0]}": a.nav for (s, r), a in group.items()}
            page(
                f"compare_{scope}.html",
                scope + " · " + period(group),
                [
                    links(group),
                    lines(chart_data, "共同区间净值 · 期初 100", "点"),
                    table(comp),
                ],
            )
    else:
        blocks.extend([table(aligned), links(frames)])
        for col, label in (
            [("ret", "日收益 (%)"), ("vol20", "20 日年化波动 (%)")]
            + [(f"er{n}", f"{n} 日 ER") for n in windows]
            + [(f"r{n}", f"{n} 日收益 (%)") for n in windows]
        ):
            blocks.append(
                lines(
                    {
                        s: x[col] * (1 if col.startswith("er") else 100)
                        for (s, _), x in common.items()
                    },
                    label,
                    label,
                )
            )
    blocks.append('<h2 id="methods">参数与口径</h2>')
    blocks.append(
        markdown(f"""来源 {data["source"]} · 获取 {data["acquired"]} · XSHG 交易日历 · 重叠记录 {data["duplicates"]} · 非法收盘 {data["invalid"]} · 日历外 {data["off_calendar"]}。

收益采用简单收益连乘，样本标准差按 √252 年化。ER 为绝对净变化除以绝对路径长度，平坦时无定义，不代表趋势概率。{windows} 日收益重叠，仅作描述。

所有规则使用收盘指数。信号延迟两个交易日计收益，预热缺失不作空仓。切换率按相邻有效仓位变化计算，持仓长度不含空仓。净值各段期初 100，回撤为净值除以含期初的历史峰值减一，最大回撤取最负值。正收益日比例包含有效空仓日，不是逐笔胜率。比较取最长共同连续段并重置净值和峰值。

忽略交易成本、杠杆、保证金和真实换月执行。研究指数及理论净值不代表真实账户或未来表现。""")
    )
    for s, q in data["quality"].items():
        blocks.append(
            markdown(
                f"{symbols[s]} · **{s}** {q['first']} 至 {q['last']} · 换月 {q['rolls']} · 缺失收益 {len(q['missing'])} 日（明细见运行记录）"
            )
        )
    for r, (label, description) in rules.items():
        blocks.append(
            markdown(
                f"**{label}** ({r}) · {description} · {cfg['parameters'].get(r, {})}"
            )
        )
    page("index.html", title, blocks)
    for key, x in frames.items():
        s, r = key
        subset = history[(history.symbol == s) & (history.strategy == r)]
        label = s + " · " + (rules[r][0] if rules else title)
        intro = (
            markdown(
                f"{rules[r][1]} · {cfg['parameters'].get(r, {})} · [同品种比较](compare_{s}.html) · [同策略比较](compare_{r}.html)"
            )
            if rules
            else links(frames)
        )
        page(link(key), label, [intro, *details(key, x, subset, windows, bool(rules))])
