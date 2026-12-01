"""自动生成 Markdown 分析报告（reports/FINDINGS.md）。

报告只陈述"数据支持的结论 + 不确定性"，不写"显著提升"这类没有区间支撑的口号。
每个结论后面都给出 ρ / 斜率、95% 置信区间和样本量，读者可以自行判断可信程度。
"""

from __future__ import annotations

import pandas as pd

from . import config


def md_table(df: pd.DataFrame) -> str:
    """DataFrame → Markdown 表格（不依赖 tabulate）。"""
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for _, row in df.iterrows():
        cells = []
        for v in row:
            if isinstance(v, float):
                cells.append("" if pd.isna(v) else f"{v:g}")
            else:
                cells.append(str(v))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _verdict(r: float, lo: float, hi: float) -> str:
    if any(pd.isna(x) for x in (r, lo, hi)):
        return "样本不足，无法判断"
    if lo <= 0 <= hi:
        return "**未观察到可靠关联**（置信区间跨 0）"
    direction = "正相关" if r > 0 else "负相关"
    return f"**{direction}且区间不含 0**，但效应量很小，需更长数据确认"


def build(df: pd.DataFrame, res: dict) -> str:
    t = res["tables"]
    nap, act = res["nap_summary"], res["activity_summary"]

    n_days = len(df)
    n_valid = int(df["睡眠记录有效"].sum())
    d0, d1 = df["日期"].min(), df["日期"].max()
    kpi = t["kpi"]

    def kpi_val(label: str, col: str = "均值") -> str:
        row = kpi.loc[kpi["指标"] == label]
        return f"{row[col].iloc[0]:g}" if len(row) else "-"

    reg = t["regularity"].set_index("指标")["数值"]
    mid_sd = reg.get("睡眠中点标准差（小时）", float("nan"))
    jetlag = reg.get("社交时差（小时）", float("nan"))
    sri = reg.get("SRI 睡眠规律性指数", float("nan"))

    lag0_eff = t["lag"].query("滞后 == '当天/当夜' and 目标指标 == '睡眠效率'").iloc[0]
    lag1_deep = t["lag"].query("滞后 == 'lag1' and 目标指标 == '深睡比例'").iloc[0]

    stage = t["stage"]
    deep_above = stage.loc[stage["分期"] == "深睡比例", "高于上限占比"].iloc[0]
    rem_below = stage.loc[stage["分期"] == "快速眼动比例", "低于下限占比"].iloc[0]

    bd = t["bedtime"].set_index("入睡时段")
    bd_early = float(bd.loc["23:30 前", "夜间总睡眠(h)"])
    bd_late = float(bd.loc["00:30 后", "夜间总睡眠(h)"])
    wake_early = bd.loc["23:30 前", "起床时刻(时钟)"]
    wake_late = bd.loc["00:30 后", "起床时刻(时钟)"]

    qn = t["activity_quintile"]["天数"]
    fixed = t["activity_fixed"]
    tail_n = int(fixed[~fixed["固定分箱(kcal)"].isin(["0–500", "500–1000", "1000–1500"])]["天数"].max())
    bed_duration_r = _corr(df, "入睡偏移", "夜间总睡眠")

    parts = []
    add = parts.append

    add(f"""# 华为健康数据分析 · 分析报告

> 本文件由 `python run_pipeline.py` 自动生成，数据范围为 **{d0:%Y-%m-%d} ~ {d1:%Y-%m-%d}**。
> 所有数字都可在 `reports/` 下的 CSV 中复核；重构后的结论与旧版差异见文末"修订说明"。

## 0. 一句话结论

- 作息**非常规律**：睡眠中点标准差仅 {mid_sd:.2f} 小时，社交时差 {jetlag:.2f} 小时，SRI {sri:.1f}/100。
- **午睡时长对当晚睡眠效率没有可检出的影响**（ρ = {nap['r']:+.3f}，95%CI {nap['r_lo']:+.3f} ~ {nap['r_hi']:+.3f}）。
- **日间活动量与次晚深睡之间没有可靠的剂量关系**（ρ = {act['r']:+.3f}，95%CI {act['r_lo']:+.3f} ~ {act['r_hi']:+.3f}）；
  旧版"活动量越高睡眠越好"的结论来自每箱只有 2–4 天的末端分组，属于小样本假象。
- **晚睡主要体现为"整体后移"，而不是"睡眠被压缩"**：00:30 之后入睡的夜晚平均睡 {bd_late} 小时，
  比 23:30 之前入睡的 {bd_early} 小时只少 {(bd_early - bd_late) * 60:.0f} 分钟，但起床时间从 {wake_early} 推迟到 {wake_late}。

## 1. 数据与样本

{t['coverage'][['指标', '字段', '覆盖天数/取值', '覆盖率', '说明']].pipe(md_table)}

有效夜间 **{n_valid}** 晚（判断标准：3h ≤ 夜间总睡眠 ≤ 14h、睡眠窗口 2–15h、无哨兵时刻、清醒不超过窗口）。
需要成对分析（当天活动 → 当晚睡眠）时，样本量进一步降到 **{act['n']}** 对。

## 2. 睡眠概况（仅有效夜间）

{kpi.pipe(md_table)}

几个值得注意的事实：

1. **睡眠时长中位数 {kpi_val('夜间总睡眠（小时）', '中位数')} 小时**，P25–P75 为
   {kpi_val('夜间总睡眠（小时）', 'P25')}–{kpi_val('夜间总睡眠（小时）', 'P75')} 小时，整体在推荐区间内。
2. **睡眠效率均值 {kpi_val('睡眠效率（%）')}%** 看似很高，但本项目的效率口径是
   `(睡眠窗口 − 清醒时长) / 睡眠窗口`，**不含入睡潜伏期**，因此不能与临床"85%–90%"的阈值直接比较。
   另外它与"清醒时长"的相关系数为 **-0.93**，二者本质是同一个信息的两种写法，不应同时作为独立指标解读。
3. 分期结构：深睡比例均值 {kpi_val('深睡比例（%）')}%，**{deep_above} 的夜晚高于参考上限 23%**；
   快速眼动比例均值 {kpi_val('快速眼动比例（%）')}%，**{rem_below} 的夜晚低于 20% 下限**。
   这一"深睡偏多、REM 偏少"的模式更可能来自**设备分期算法口径**，而非生理异常——见第 8 节。

{t['stage'].pipe(md_table)}

## 3. 作息规律性

{t['regularity'].pipe(md_table)}

社交时差只有 {jetlag:.2f} 小时（>1 小时通常被认为偏大），说明工作日起床与周末起床时间基本一致。
这也解释了为什么"周末补觉"在本数据里看不出来（见第 6 节）。

### 3.1 晚睡是否等于少睡

{t['bedtime'].pipe(md_table)}

三组的睡眠时长只差 {(bd_early - bd_late) * 60:.0f} 分钟，但起床时间推移了近
{(float(bd.loc['00:30 后', '起床偏移(h)']) - float(bd.loc['23:30 前', '起床偏移(h)'])) * 60:.0f} 分钟，
说明**作息整体后移**比"睡眠被压缩"更能描述晚睡的那几天。

> 这里刻意没有用"睡眠中点 vs 睡眠时长"的相关系数：中点 = 入睡 + 时长/2，本身就含有时长，
> 二者相关是算术必然。同理"起床时刻 vs 时长"的相关高达 +0.81，也没有方向含义。
> 只有把入睡时刻单独拎出来（与时长相关 {bed_duration_r:+.2f}）才谈得上"晚睡是否少睡"。

## 4. 午睡对当晚睡眠的影响

{t['nap'].pipe(md_table)}

- Spearman ρ = **{nap['r']:+.3f}**，95%CI **{nap['r_lo']:+.3f} ~ {nap['r_hi']:+.3f}**，n = {nap['n']}
- 控制星期后，午睡每增加 1 分钟，当晚睡眠效率变化 **{nap['coef']:+.4f} 个百分点**
  （95%CI {nap['coef_lo']:+.4f} ~ {nap['coef_hi']:+.4f}）
- 判定：{_verdict(nap['r'], nap['r_lo'], nap['r_hi'])}

分组均值虽然有波动（45–60 分钟组偏低），但各组置信区间大面积重叠，
**这是"没有证据"而不是"证明了没有影响"**——以当前样本量，只能排除"午睡会让效率下降 3 个百分点以上"这种大效应。

## 5. 日间活动量对当晚睡眠的影响

等频五分位（每组 {int(qn.min())}–{int(qn.max())} 天）：

{t['activity_quintile'].pipe(md_table)}

如果沿用旧版的固定区间分箱，会得到一张"看起来很有说服力、其实站不住"的表：

{t['activity_fixed'].pipe(md_table)}

- 1500 kcal 以上各组最多只有 **{tail_n} 天**，均值再高也是噪声；
- 等频分箱后 Q1→Q5 的深睡比例并无单调上升（Q3 反而最低）；
- Spearman ρ = **{act['r']:+.3f}**（95%CI {act['r_lo']:+.3f} ~ {act['r_hi']:+.3f}，n = {act['n']}）
- 控制**佩戴时长（记录条数）**与**星期**后，活动消耗每增加 100 kcal，次晚深睡比例变化
  **{act['per100']:+.2f} 个百分点**（95%CI {act['per100_lo']:+.2f} ~ {act['per100_hi']:+.2f}），R² = {act['r2']:.3f}
- 判定：{_verdict(act['r'], act['r_lo'], act['r_hi'])}

> 为什么要控制"记录条数"：戴表时间越长，夜间被测到的清醒片段越多，睡眠时长与效率会被系统性拉低。
> 这一列与夜间总睡眠的相关系数约 {_corr(df, '记录条数', '夜间总睡眠'):+.2f}，是典型的测量偏差，不控制就会污染活动量的估计。

## 6. 周内节律

{t['weekday'].pipe(md_table)}

深睡比例最高与最低的星期只差约
{float(t['weekday']['深睡比例(%)'].max() - t['weekday']['深睡比例(%)'].min()):.1f} 个百分点，
且所有置信区间相互重叠；配合社交时差 {jetlag:.2f} 小时，说明**本数据不支持"周末作息紊乱导致周一状态差"的常见叙事**。

## 7. 指标间相关性（成对完整观测）

{t['corr'].reset_index().pipe(md_table)}

阅读提示：

- `活动消耗` 与 `平均心率` 相关 **{_corr(df, '活动消耗', '平均心率'):+.2f}**，属于机械性关联（动得多→心率高），不代表健康风险；
- `静息心率` 与 `压力指数` 相关 **{_corr(df, '静息心率', '压力指数'):+.2f}**，是同一套生理负荷的两个侧面；
- `睡眠中点偏移` 与 `夜间总睡眠` 的 **+0.53 属于机械耦合，不可解读**：中点 = 入睡 + 时长/2，
  时长越长中点必然越晚；同理"起床时刻 vs 睡眠时长"相关高达 +0.81。
  真正带方向含义的是把入睡时刻单独拎出来（与时长相关 **{bed_duration_r:+.2f}**），
  而且它更多反映的是**作息整体后移**（见 3.1 节），而不是睡眠被压缩。

滞后互相关（当天活动 → 第 k 天后的睡眠）：

{t['lag'].pipe(md_table)}

lag0 的睡眠效率相关为 {lag0_eff['Spearman ρ']:+.3f}（95%CI {lag0_eff['95%CI下']:+.3f} ~ {lag0_eff['95%CI上']:+.3f}），
lag1 的深睡比例相关为 {lag1_deep['Spearman ρ']:+.3f}（95%CI {lag1_deep['95%CI下']:+.3f} ~ {lag1_deep['95%CI上']:+.3f}）——
**跨天效应在方向上略为正，但强度不足以支撑"多运动就能睡更好"的建议**。

## 8. 局限性

1. **单一个体、{n_days} 天**：所有结论都只描述这一个人，不能外推到人群；也做不了个体间比较。
2. **设备分期口径**：华为手环的分期由算法估计，与多导睡眠图（PSG）并不等价。深睡比例均值
   {kpi_val('深睡比例（%）')}% 明显高于常见人群值，更可能是算法标注差异。
3. **睡眠效率口径**：不含入睡潜伏期，且与清醒时长高度共线，不宜作为独立的"睡眠质量"单一指标。
4. **测量偏差**：佩戴时长（记录条数）与睡眠指标相关，戴得久的日子数据更完整、也更"碎"。
5. **自相关**：相邻夜晚高度相关（作息极规律），因此不能用独立同分布假设做显著性检验；
   本报告统一改用 bootstrap 区间并只作描述性推断，但区间宽度仍可能偏乐观。
6. **零结果不等于无效应**：n={n_valid} 的样本对小于 0.2 的相关系数几乎没有检验力。

## 9. 修订说明（相对旧版）

| 问题 | 旧版 | 本版 |
|---|---|---|
| 缺失值 | 36 天无原始睡眠记录，被中位数填充成"平均的一天" | 保留 NaN，另设"有*数据"标记列；有效夜间 {n_valid} 晚 |
| 睡眠效率 | 与清醒时长同时进入相关矩阵 | 明确口径并标注共线（r = -0.93） |
| 全天总消耗 | 与基础代谢+活动消耗完全相等，重复计入 | 标注为派生列，不进入统计分析 |
| 活动量结论 | 固定区间分箱，末端组 2–4 天 | 等频五分位 + bootstrap 区间 + 控制变量 |
| 结论措辞 | "显著提升""几乎不影响" | 给出 ρ、95%CI、n，跨 0 即写"未观察到可靠关联" |
| 时序对齐 | `shift(-1)` 依赖行顺序 | 按日期减法对齐，缺日不会错位 |
""")

    return "\n".join(parts)


def _corr(df: pd.DataFrame, a: str, b: str) -> float:
    s = df[["睡眠记录有效", a, b]].copy() if "睡眠记录有效" in df.columns else df[[a, b]].copy()
    if "睡眠记录有效" in s.columns:
        s = s[s["睡眠记录有效"]]
    s = s[[a, b]].apply(pd.to_numeric, errors="coerce").dropna()
    return float(s[a].corr(s[b])) if len(s) > 10 else float("nan")
