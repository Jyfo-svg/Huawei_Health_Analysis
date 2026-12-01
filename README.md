# 华为健康数据分析 · Huawei Health Analysis

> 用自己的穿戴设备数据回答一个问题：**到底是什么在影响我的睡眠质量？**
> 本项目把华为隐私中心导出的原始 JSON 做成一条可复现的 ETL → 清洗 → 统计推断 → 可视化流水线，
> 并且刻意把"结论有多可信"写在结论旁边。

**数据范围**：2025-05-18 ~ 2026-03-24，共 311 天；其中**有效夜间 241 晚**，可做"当天活动 → 当晚睡眠"配对的有 **229 对**。
**技术栈**：Python（pandas / numpy / Pillow）· MySQL · Tableau Public

---

## 为什么这个项目和"跑个 `df.corr()`"不一样

| 常见做法 | 本项目做法 |
|---|---|
| 缺失值一律 `fillna(median)` | 缺失保留 `NaN`，另设"有*数据"标记列；`0` 与"缺失"严格区分 |
| 按固定宽度分箱，末端组只剩几天也照用 | **等频五分位**同时输出固定分箱，把每组样本量直接摆在表里 |
| "显著提升""明显改善" | 一律给 **bootstrap 95% 置信区间**，区间跨 0 就写"未观察到可靠关联" |
| 把相关性当因果 | 分析活动量时**控制佩戴时长与星期**，并单列测量偏差 |
| notebook 里写死 `D:\` 绝对路径 | `src/` 分层 + 一条 `python run_pipeline.py` 复现全部产物 |

这些不是洁癖：本项目最早那版就踩了上面每一个坑——有 **36 天数据其实是中位数填充伪造出来的**，
"活动量越高睡眠越好"的结论建立在每组只有 2 天的末端分箱上。修复过程与对照见
[`reports/FINDINGS.md`](reports/FINDINGS.md) 第 9 节。

---

## 目录结构

```
Huawei_Health_Analysis/
├── src/                      # 所有逻辑（notebook 只是叙述层）
│   ├── config.py             # 路径 / 常量 / 字段定义，全部相对仓库根目录
│   ├── parse.py              # 原始 JSON → 每日聚合（不做任何填补）
│   ├── dataset.py            # 多源合并 + 派生指标 + 数据质量标记
│   ├── analysis.py           # 等频分箱、bootstrap 区间、控制变量回归、SRI
│   ├── figures.py            # 用 Pillow 直接绘图（不依赖 matplotlib）
│   └── report.py             # 生成 Markdown 报告
├── run_pipeline.py           # 一键复现入口
├── notebook/                 # 01 解析 → 02 清洗 → 03 分析（演示 + 说明）
├── sql/                      # 建表、导入、分析查询、数据质量体检
├── data/
│   ├── raw/                  # 原始导出（160 MB，已 gitignore）
│   ├── interim/              # 从 200 MB 大导出里抽出的小表（30 KB，可入库）
│   └── processed/            # 输出宽表（缺失留空）
├── reports/                  # 分析表 CSV + FINDINGS.md（自动生成）
├── images/                   # 图表
└── tableau/                  # 4 个 Tableau 打包工作簿
```

## 快速开始

```bash
pip install -r requirements.txt
python run_pipeline.py
```

产物：`data/processed/*.csv`、`reports/*.csv`、`reports/FINDINGS.md`、`images/fig_*.png`。

原始 JSON 体积较大且含个人健康信息，**不纳入仓库**。自行导出后放到 `data/raw/`（或用 `HH_RAW_DIR` 指定目录），
隐私中心那个约 200 MB 的 `Health detail data & description` 目录用环境变量 `HUAWEI_EXPORT_DIR` 指向即可，
首次解析后会缓存成 `data/interim/health_detail_daily.csv`，之后不再需要原始大目录。

---

## 分析结论（全部带区间）

| # | 结论 | 证据 |
|---|---|---|
| 1 | **作息非常规律**：睡眠中点标准差 1.02 h，社交时差 0.04 h，SRI 86.5/100 | `reports/07_regularity.csv` |
| 2 | **晚睡主要推迟起床，而不是压缩睡眠**：00:30 后入睡平均睡 7.22 h，比 23:30 前少 22 分钟，但起床晚 79 分钟 | `reports/09_bedtime_groups.csv` |
| 3 | **午睡时长与当晚睡眠效率无可检出关联**：ρ = −0.02（95%CI −0.15 ~ +0.11，n=229） | `reports/02_nap_effect.csv` |
| 4 | **日间活动量与次晚深睡无可检出关联**：ρ = +0.07（95%CI −0.07 ~ +0.20）；控制佩戴时长与星期后，每 100 kcal 仅 +0.08 个百分点（95%CI −0.21 ~ +0.30） | `reports/03_activity_quintile.csv` |
| 5 | **深睡偏多、REM 偏少**：深睡 25.3%（61% 的夜晚高于 23% 上限），REM 16.9%（78% 的夜晚低于 20% 下限） | `reports/08_stage_reference.csv` |

第 4 条尤其值得看：**固定区间分箱会得到"活动越多睡越好"的完美曲线，等频分箱后立刻消失**。

<p align="center">
  <img src="images/fig_02_activity_vs_deep_sleep.png" width="900">
</p>

<p align="center">
  <img src="images/fig_03_nap_vs_sleep_efficiency.png" width="900">
</p>

<p align="center">
  <img src="images/fig_05_sleep_regularity.png" width="900">
</p>

---

## 数据质量：先把"能不能用"说清楚

<p align="center">
  <img src="images/fig_01_data_coverage.png" width="900">
</p>

- 睡眠数据 2025-06-20 才开始有记录，此前 33 天在旧版里被中位数填成了"平均的一天"；
- 华为对"未识别到有效睡眠区间"的日子会写入 `23:59` 哨兵值，这类夜晚窗口长达 22–24 小时，已判为无效；
- 设备在导出当日（2026-03-24）尚未记录完整，日间指标置空、只保留睡眠。

---

## 方法论要点

1. **不做缺失填充**：需要可用样本的分析各自 `dropna()`，而不是先填满再算。
2. **等频分箱**：每组样本量平衡，末端小样本无处躲藏。
3. **bootstrap 2000 次**给出置信区间，不依赖 scipy / statsmodels。
4. **控制变量**：活动量回归里加入"记录条数（佩戴时长代理）"与"星期"哑变量。
5. **时序对齐用日期减法**，不用 `shift(-1)`，中间缺日不会错位一格。
6. **识别机械耦合**：睡眠中点 = 入睡 + 时长/2，与睡眠时长的 +0.53 相关是算术必然，
   真正有方向含义的是单独看入睡时刻（−0.17）——详见 03 notebook。

细节见 [`docs/METHODS.md`](docs/METHODS.md) 与 [`docs/DATA_DICTIONARY.md`](docs/DATA_DICTIONARY.md)。

---

## 可视化

项目里有两套可视化，用途不同：

**① 本仓库生成的静态图**（`images/fig_*.png`，由 `src/figures.py` 用 Pillow 绘制）

| 图 | 说明 |
|---|---|
| `fig_01_data_coverage.png` | 各数据源逐日覆盖情况 |
| `fig_02_activity_vs_deep_sleep.png` | 活动五分位 vs 次晚深睡（含 CI） |
| `fig_03_nap_vs_sleep_efficiency.png` | 午睡分组 vs 次晚睡眠效率（含 CI） |
| `fig_04_weekday_deep_sleep.png` | 各星期深睡比例（含 CI） |
| `fig_05_sleep_regularity.png` | 入睡时刻 / 睡眠中点的时间序列 |
| `fig_06_sleep_stage_reference.png` | 分期结构 vs 成人参考区间 |

**② Tableau Public 交互看板**（`tableau/*.twbx`，基于早期数据版本，指标已按当前口径重算，交互体验保留）

- [心率极值分布折线图](https://public.tableau.com/views/_17791975306010/sheet2?:language=zh-CN&:display_count=n&:origin=viz_share_link:showVizHome=no&:embed=true)
- [睡眠状态比例饼图](https://public.tableau.com/views/_17795222181400/1?:language=zh-CN&:display_count=n&:origin=viz_share_link:showVizHome=no&:embed=true)
- [午睡与睡眠效率关系图](https://public.tableau.com/views/_17792850698100/1?:language=zh-CN&:display_count=n&:origin=viz_share_link:showVizHome=no&:embed=true)
- [活动量与睡眠质量组合图](https://public.tableau.com/views/_17797222622070/2?:language=en-US&:display_count=n&:origin=viz_share_link:showVizHome=no&:embed=true)

![活动量与睡眠质量指标组合图](images/activity_vs_sleep_quality_metrics.png)

---

## SQL 部分

| 文件 | 作用 |
|---|---|
| [`sql/01_create_table.sql`](sql/01_create_table.sql) | 建表，39 列与 CSV 严格对应，utf8mb4 + 日期主键 |
| [`sql/02_import.sql`](sql/02_import.sql) | `LOAD DATA LOCAL INFILE` 导入（注意 LF 行尾） |
| [`sql/03_activity_vs_sleep_quality.sql`](sql/03_activity_vs_sleep_quality.sql) | 等频五分位 + 固定分箱对照 + 佩戴时长分组；修复了旧版 `CASE WHEN` 区间空洞与 `LEAD` 缺 `ORDER BY` 的问题 |
| [`sql/04_data_quality.sql`](sql/04_data_quality.sql) | 覆盖率、内部一致性、无效夜间、按月覆盖 |

## 局限性

1. **单一个体**：所有结论只描述这一个人，不能外推到人群。
2. **设备分期口径**：可穿戴分期由算法估计，与多导睡眠图（PSG）不等价，深睡百分比不可与临床数值直接比较。
3. **睡眠效率不含入睡潜伏期**，且与清醒时长共线（r = −0.93），不是独立的"睡眠质量"指标。
4. **自相关**：相邻夜晚高度相关，不能用独立同分布假设做显著性检验；本项目的 bootstrap 区间仍可能偏乐观。
5. **零结果 ≠ 无效应**：n ≈ 241 对小于 0.2 的相关系数几乎没有检验力。

## Roadmap

- [ ] 把睡眠中点、工作日/周末节律做成 Tableau 仪表板
- [ ] 引入静息心率 / 血氧 / 压力做多变量模型（当前仅作相关性展示）
- [ ] 用周期图分析睡眠时长的周节律（7 天/14 天）
- [ ] 历史提交里仍存有 160 MB 原始 JSON，计划用 `git filter-repo` 彻底瘦身

## 许可

个人数据分析项目，代码采用 MIT License；`data/` 下含个人健康数据，未随仓库分发。
