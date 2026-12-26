# info · 国内期货画像研究

按 [SPEC.md](SPEC.md) 研究单品种连续指数和九个固定方向模型的历史行为。只做描述统计，忽略成本、执行和资金管理，不能视为实盘业绩或预测。

## 运行

在 Git 工作树根目录使用 [uv](https://docs.astral.sh/uv/) 和 Python 3.13。首次获取行情需要联网。

```sh
uv sync --locked
uv run poe fetch
uv run poe all
uv run poe test
```

- 双击 [品种总览](results/instrument_profile/index.html) 或 [策略矩阵](results/strategy_profile/index.html)。保留同目录的详情页和 plotly.min.js，可断网浏览。点击表头排序，从“打开”进入详情，矩阵左上角选择指标，旁边有跨品种、跨策略及组合链接。
- `uv run --offline poe all` 依次运行 `prepare`、`instruments` 和 `strategies`。准备数据一次后，可独立运行 `uv run --offline poe instruments` 或 `uv run --offline poe strategies`。研究入口在 analysis/，可复用函数在 src/info/。
- 在 research.toml 中调整 markets、start、end（YYYY-MM-DD 字符串）、windows 和 parameters。空日期在下载时取北京时间昨天及之前十年，在重算时沿用快照范围。仅使用获取日前的完整交易日。品种使用新浪大写代码，交易所用 SHFE、DCE、CZCE、CFFEX、INE 或 GFEX。扩大覆盖范围须重新 fetch。修改品种或日期后重新 prepare。
- 每次 fetch 新建 data/raw/时间戳/，默认选最近完成的快照。指定 snapshot 为已有目录名可固定输入。按 manifest.json 中的 git、config、data.sha256 复算并校验，保留原始目录和 uv.lock。data/processed/ 的 daily.parquet、continuous.parquet 与 input.json 可由 prepare 重建。results/ 下每个研究目录可删除重建，重复运行覆盖同名结果。

## 数据与口径

参考 [AKShare 新浪接口](https://github.com/akfamily/akshare/blob/main/akshare/futures/futures_zh_sina.py)，直接用标准库保存新浪财经具体合约日线 JSONP。中金所兼取旧接口，重叠时优先包含持仓量的通用接口。请求研究年份至次年的各交割月份，空响应不产生报价。来源、获取时间和接口名见 source.json。仅限有权使用的本地研究，遵守数据提供方条款，仓库不分发行情及报告。

也可用 `uv run poe fetch path/to/daily.parquet` 或 `uv run poe fetch path/to/daily.csv` 导入本地快照，然后运行 all。每行一个具体合约交易日，字段 date、symbol、contract、close、volume、source，建议保留 exchange、open、high、low、interest、settlement。日期用 ISO 格式。重复键取最后一行，非正或非有限收盘不可用。输入须覆盖研究所需的各合约。

- 使用 exchange-calendars 的 XSHG 作为六所共同交易日历代理。交易所特殊休市、历史合约缺档和稀疏成交会限制覆盖与选约精度。超出日历支持范围会报错。数据源可用合约中的昨日成交量首位决定今日合约，同量取代码最小，零成交不参与。按该合约今昨收盘比连乘，构造基值 100 的研究指数，并非官方主力或滚动账户。行情缺口不补价，缺失收益分段，重新定基并预热。
- 信号为收盘指数上的 −1、0、1 或缺失，仓位滞后两行。季节性只统计此前完整同月。净值从 100 连乘，回撤相对含初值的历史峰值，最负值为最大回撤。年化波动采用样本标准差乘 √252，布林带使用总体标准差。切换率包括进出空仓，持仓长度按连续同向非零仓位计算，含样本边界截断段。日胜率包含有效空仓日。重叠窗口不假设独立。
- series.parquet 按 symbol、strategy、date 标识，ret、drawdown 和 vol20 使用小数。品种行的 strategy 为 instrument。metrics.parquet 按指标、窗口、单位记录数值及 n、start、end，百分数已乘 100。scope 为 history 时使用各自历史，存在内部中断时不报告全期连乘收益。common、品种代码或策略 ID 分别表示全矩阵、同品种或同策略的最长共同连续收益区间，重新计算净值、峰值和行为。无交集时保留缺失。比较窗口很短时应结合各自样本数阅读。

## 复用与引用

遵循 [Research Compendium](https://book.the-turing-way.org/reproducible-research/compendia/)、[Wilson 等](https://doi.org/10.1371/journal.pcbi.1005510) 和 [CCDS](https://cookiecutter-data-science.drivendata.org/opinions/) 分离研究入口、包、数据与成果。参考 [Kaufman ER](https://help.tc2000.com/m/69404/l/749623-kaufman-efficiency-ratio)、[Moskowitz 等](https://doi.org/10.1016/j.jfineco.2011.11.003)、[Carver](https://www.systematicmoney.org/advanced-futures)，采用无符号效率及固定窗口方向规则，省略风险缩放和组合构造。

- Pandas 2.3.3、NumPy 2.5.5（BSD 系）、PyArrow 27 和 exchange-calendars 4.13.4（Apache-2.0）提供窗口、路径计算、Parquet 和日历。
- [Plotly 7.3.0](https://plotly.com/python/interactive-html-export/)（MIT）、[Bokeh 3.10.2](https://docs.bokeh.org/en/latest/docs/user_guide/interaction/widgets.html) 和 Python-Markdown 3.11.5（BSD-3-Clause）提供离线图表、可排序数据表和页面内容。版本以 uv.lock 和运行记录为准。
- [QuantStats 收益预处理](https://github.com/ranaroussi/quantstats/blob/main/quantstats/utils.py) 有缺失填零路径，无法直接保留本研究的分段口径。统一用 Pandas 测量，两项报告直接消费同一批数值。静态页面和相对链接已覆盖所需导航，未增加 [Quarto](https://quarto.org/docs/dashboards/) 外部渲染环境。
