"""统计分析层：所有结论都由这里的函数产出，可复现、带不确定性度量。

方法取向
--------
1. **不做固定区间分箱**。旧版按 500 kcal 等固定宽度分箱，结果顶端两组只有 4 天样本，
   却支撑了"活动量越高睡眠越好"的结论。本版同时输出等频分位数分箱与固定分箱，
   让样本量直接暴露在表格里。
2. **不做显著性口号**。全部用 bootstrap 重抽样（2000 次）给出 95% 置信区间，
   置信区间跨 0 就明确写"未观察到可靠关联"。
3. **活动量分析加入控制变量**：佩戴时长（记录条数）与星期几，避免把
   "戴表久 → 测到更多短睡" 的测量偏差误读成因果。
4. **时序对齐用日期减法**，而不是 shift()，避免中间缺日时错位一格。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config
from .parse import parse_sleep_intervals

METRICS = ["夜间总睡眠", "深睡比例", "睡眠效率", "清醒时长", "睡眠记录有效", "睡眠中点偏移"]


# --------------------------------------------------------------------------
# 统计工具
# --------------------------------------------------------------------------
def _clean(x) -> np.ndarray:
    return np.asarray(pd.Series(x).dropna(), dtype=float)


def boot_mean_ci(x, n: int = config.N_BOOT, seed: int = config.RANDOM_SEED):
    """均值及其 bootstrap 95% 置信区间。"""
    a = _clean(x)
    if len(a) == 0:
        return np.nan, np.nan, np.nan, 0
    if len(a) < 5:
        m = a.mean()
        return m, np.nan, np.nan, len(a)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(a), size=(n, len(a)))
    draws = a[idx].mean(axis=1)
    return float(a.mean()), float(np.percentile(draws, 2.5)), float(np.percentile(draws, 97.5)), len(a)


def spearman_ci(x, y, n: int = config.N_BOOT, seed: int = config.RANDOM_SEED):
    """Spearman 秩相关及其 bootstrap 置信区间（不依赖 scipy）。"""
    d = pd.DataFrame({"x": pd.Series(x), "y": pd.Series(y)}).dropna()
    if len(d) < 10:
        return np.nan, np.nan, np.nan, len(d)
    rx, ry = d["x"].rank().to_numpy(), d["y"].rank().to_numpy()
    r = float(np.corrcoef(rx, ry)[0, 1])
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(d), size=(n, len(d)))
    draws = np.array([np.corrcoef(rx[i], ry[i])[0, 1] for i in idx])
    return r, float(np.nanpercentile(draws, 2.5)), float(np.nanpercentile(draws, 97.5)), len(d)


def ols_boot(df: pd.DataFrame, y: str, x: str, controls: list[str], n: int = config.N_BOOT,
             seed: int = config.RANDOM_SEED):
    """带控制变量的 OLS，返回 x 的系数、bootstrap 区间与样本量。

    控制变量里的分类列（星期）自动展开为哑变量。
    """
    d = df[[y, x] + controls].dropna().copy()
    if len(d) < 30:
        return dict(coef=np.nan, lo=np.nan, hi=np.nan, n=len(d), r2=np.nan)
    X = pd.get_dummies(d[controls], drop_first=True).astype(float)
    X.insert(0, "const", 1.0)
    X.insert(1, x, d[x].to_numpy())
    Y = d[y].to_numpy()

    def fit(Yv, Xv):
        beta, *_ = np.linalg.lstsq(Xv, Yv, rcond=None)
        return beta

    beta = fit(Y, X.to_numpy())
    pred = X.to_numpy() @ beta
    ss_res = float(((Y - pred) ** 2).sum())
    ss_tot = float(((Y - Y.mean()) ** 2).sum())
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else np.nan

    rng = np.random.default_rng(seed)
    Xv = X.to_numpy()
    draws = []
    for _ in range(n):
        i = rng.integers(0, len(d), len(d))
        try:
            draws.append(fit(Y[i], Xv[i])[1])
        except np.linalg.LinAlgError:
            continue
    return dict(
        coef=float(beta[1]),
        lo=float(np.percentile(draws, 2.5)),
        hi=float(np.percentile(draws, 97.5)),
        n=len(d),
        r2=float(r2),
    )


def add_next_night(df: pd.DataFrame) -> pd.DataFrame:
    """把第 t+1 天的夜间指标挂到第 t 天（白天活动 → 当晚睡眠）。"""
    nxt = df[["日期"] + METRICS].copy()
    nxt["日期"] = nxt["日期"] - pd.Timedelta(days=1)
    nxt = nxt.rename(columns={c: f"{c}_次晚" for c in METRICS})
    return df.merge(nxt, on="日期", how="left")


# --------------------------------------------------------------------------
# 1. 描述性统计
# --------------------------------------------------------------------------
KPI_COLS = [
    ("夜间总睡眠", "夜间总睡眠（小时）"),
    ("在床时间", "睡眠窗口（分钟）"),
    ("睡眠效率", "睡眠效率（%）"),
    ("深睡时长", "深睡时长（分钟）"),
    ("浅睡时长", "浅睡时长（分钟）"),
    ("REM时长", "快速眼动时长（分钟）"),
    ("清醒时长", "夜间清醒时长（分钟）"),
    ("深睡比例", "深睡比例（%）"),
    ("浅睡比例", "浅睡比例（%）"),
    ("快速眼动比例", "快速眼动比例（%）"),
    ("午睡时长", "午睡时长（分钟）"),
    ("入睡偏移", "入睡时刻（距 18:00 小时）"),
    ("总步数", "日步数"),
    ("活动消耗", "活动消耗（kcal）"),
    ("静息心率", "静息心率（bpm）"),
    ("平均血氧", "血氧（%）"),
    ("压力指数", "压力指数"),
]


SLEEP_METRIC_COLS = {
    "夜间总睡眠", "在床时间", "睡眠效率", "深睡时长", "浅睡时长", "REM时长", "清醒时长",
    "深睡比例", "浅睡比例", "快速眼动比例", "入睡偏移", "睡眠中点偏移",
}


def kpi_summary(df: pd.DataFrame) -> pd.DataFrame:
    """描述性统计。睡眠类指标只在"有效夜间"上统计，避免哨兵值/异常窗口污染。"""
    valid = df[df["睡眠记录有效"]]
    rows = []
    for col, label in KPI_COLS:
        if col not in df.columns:
            continue
        src = valid if col in SLEEP_METRIC_COLS else df
        s = pd.to_numeric(src[col], errors="coerce").dropna()
        if s.empty:
            continue
        rows.append(
            {
                "指标": label,
                "样本量": int(s.size),
                "均值": round(float(s.mean()), 2),
                "标准差": round(float(s.std()), 2),
                "P25": round(float(s.quantile(0.25)), 2),
                "中位数": round(float(s.median()), 2),
                "P75": round(float(s.quantile(0.75)), 2),
                "最小": round(float(s.min()), 2),
                "最大": round(float(s.max()), 2),
            }
        )
    return pd.DataFrame(rows)


def stage_reference(df: pd.DataFrame) -> pd.DataFrame:
    """睡眠分期结构 vs 成人参考区间。"""
    d = df[df["睡眠记录有效"]]
    rows = []
    for col, (lo, hi) in config.STAGE_REFERENCE.items():
        s = d[col].dropna()
        rows.append(
            {
                "分期": col,
                "参考区间(%)": f"{lo:.0f}–{hi:.0f}",
                "本人均值(%)": round(float(s.mean()), 1),
                "落在区间内占比": f"{((s >= lo) & (s <= hi)).mean():.0%}",
                "高于上限占比": f"{(s > hi).mean():.0%}",
                "低于下限占比": f"{(s < lo).mean():.0%}",
                "样本量": int(s.size),
            }
        )
    return pd.DataFrame(rows)


def bedtime_groups(df: pd.DataFrame) -> pd.DataFrame:
    """按入睡时刻分组，观察"晚睡"到底意味着什么。

    这里刻意不用"睡眠中点 vs 睡眠时长"的相关系数：中点 = 入睡 + 时长/2，
    本身包含时长，二者相关是算术必然（机械耦合），无法解读方向。
    改用分组比较，才能看清"整体后移"与"睡眠被压缩"的区别。
    """
    d = df[df["睡眠记录有效"]].copy()
    wake_off = d["睡眠中点偏移"] + (d["在床时间"] / 60) / 2
    d = d.assign(起床偏移=wake_off)
    d["入睡分组"] = pd.cut(
        d["入睡偏移"], [0, 6.5, 7.5, 9.0], labels=["23:30 前", "23:30–00:30", "00:30 后"]
    )
    rows = []
    for g, sub in d.groupby("入睡分组", observed=True):
        rows.append(
            {
                "入睡时段": g,
                "天数": len(sub),
                "夜间总睡眠(h)": round(float(sub["夜间总睡眠"].mean()), 2),
                "入睡时刻(时钟)": _fmt_hour(float(sub["入睡偏移"].mean())),
                "起床时刻(时钟)": _fmt_hour(float(sub["起床偏移"].mean())),
                "入睡偏移(h)": round(float(sub["入睡偏移"].mean()), 2),
                "起床偏移(h)": round(float(sub["起床偏移"].mean()), 2),
                "深睡比例(%)": round(float(sub["深睡比例"].mean()), 2),
            }
        )
    return pd.DataFrame(rows)


def _fmt_hour(offset_hours: float) -> str:
    total = (18 * 60 + offset_hours * 60) % (24 * 60)
    return f"{int(total // 60):02d}:{int(total % 60):02d}"


# --------------------------------------------------------------------------
# 2. 午睡 → 当晚睡眠
# --------------------------------------------------------------------------
def nap_effect(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    d = add_next_night(df)
    d = d[d["睡眠记录有效"] & d["睡眠记录有效_次晚"] & d["午睡时长"].notna()].copy()

    d["午睡分组"] = pd.cut(
        d["午睡时长"],
        bins=[-0.1, 0.1, 15, 30, 45, 60, 1e6],
        labels=["无午睡", "≤15min", "15–30min", "30–45min", "45–60min", ">60min"],
    )
    rows = []
    for g, sub in d.groupby("午睡分组", observed=True):
        eff, lo, hi, n = boot_mean_ci(sub["睡眠效率_次晚"])
        deep, _, _, _ = boot_mean_ci(sub["深睡比例_次晚"])
        wake, _, _, _ = boot_mean_ci(sub["清醒时长_次晚"])
        rows.append(
            {
                "午睡分组": g,
                "天数": n,
                "次晚睡眠效率(%)": round(eff, 2),
                "95%CI下": round(lo, 2),
                "95%CI上": round(hi, 2),
                "次晚深睡比例(%)": round(deep, 2),
                "次晚清醒时长(min)": round(wake, 1),
            }
        )
    table = pd.DataFrame(rows)

    r, r_lo, r_hi, n = spearman_ci(d["午睡时长"], d["睡眠效率_次晚"])
    reg = ols_boot(d, "睡眠效率_次晚", "午睡时长", controls=["星期"])
    summary = dict(r=r, r_lo=r_lo, r_hi=r_hi, n=n, coef=reg["coef"], coef_lo=reg["lo"],
                   coef_hi=reg["hi"], r2=reg["r2"], reg_n=reg["n"])
    return table, summary


# --------------------------------------------------------------------------
# 3. 日间活动 → 当晚睡眠
# --------------------------------------------------------------------------
def activity_effect(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    d = add_next_night(df)
    d = d[d["睡眠记录有效"] & d["睡眠记录有效_次晚"] & d["活动消耗"].notna()].copy()

    # 等频五分位：每组样本量平衡，避免"高端组只有 4 天"
    d["活动五分位"] = pd.qcut(d["活动消耗"], 5, labels=["Q1", "Q2", "Q3", "Q4", "Q5"])
    rows = []
    for g, sub in d.groupby("活动五分位", observed=True):
        deep, lo, hi, n = boot_mean_ci(sub["深睡比例_次晚"])
        eff, elo, ehi, _ = boot_mean_ci(sub["睡眠效率_次晚"])
        wake, _, _, _ = boot_mean_ci(sub["清醒时长_次晚"])
        rows.append(
            {
                "活动五分位": g,
                "天数": n,
                "活动消耗区间": f"{sub['活动消耗'].min():.0f}–{sub['活动消耗'].max():.0f}",
                "次晚深睡比例(%)": round(deep, 2),
                "深睡95%CI下": round(lo, 2),
                "深睡95%CI上": round(hi, 2),
                "次晚睡眠效率(%)": round(eff, 2),
                "效率95%CI下": round(elo, 2),
                "效率95%CI上": round(ehi, 2),
                "次晚清醒时长(min)": round(wake, 1),
            }
        )
    quint = pd.DataFrame(rows)

    # 旧版固定区间分箱：保留以说明"为什么不能这样分"
    fixed_bins = [0, 500, 1000, 1500, 2000, 3000, 5000, np.inf]
    fixed_labels = ["0–500", "500–1000", "1000–1500", "1500–2000", "2000–3000", "3000–5000", ">5000"]
    d["固定分箱"] = pd.cut(d["活动消耗"], bins=fixed_bins, labels=fixed_labels)
    fixed_rows = []
    for g, sub in d.groupby("固定分箱", observed=True):
        deep, lo, hi, n = boot_mean_ci(sub["深睡比例_次晚"])
        fixed_rows.append(
            {
                "固定分箱(kcal)": g,
                "天数": n,
                "次晚深睡比例(%)": round(deep, 2) if n else np.nan,
                "95%CI下": round(lo, 2) if n >= 5 else np.nan,
                "95%CI上": round(hi, 2) if n >= 5 else np.nan,
            }
        )
    fixed = pd.DataFrame(fixed_rows)

    r, r_lo, r_hi, n = spearman_ci(d["活动消耗"], d["深睡比例_次晚"])
    reg = ols_boot(d, "深睡比例_次晚", "活动消耗", controls=["记录条数", "星期"])

    # 每 100 kcal 的效应，便于解读
    per100 = reg["coef"] * 100
    summary = dict(
        r=r, r_lo=r_lo, r_hi=r_hi, n=n,
        coef=reg["coef"], coef_lo=reg["lo"], coef_hi=reg["hi"],
        per100=per100, per100_lo=reg["lo"] * 100, per100_hi=reg["hi"] * 100,
        r2=reg["r2"], reg_n=reg["n"],
        q1=float(quint.iloc[0]["次晚深睡比例(%)"]),
        q5=float(quint.iloc[-1]["次晚深睡比例(%)"]),
        fixed_max_n=int(fixed["天数"].iloc[-2]) if len(fixed) >= 2 else 0,
    )
    return quint, fixed, summary


# --------------------------------------------------------------------------
# 4. 星期节律
# --------------------------------------------------------------------------
def weekday_effect(df: pd.DataFrame) -> pd.DataFrame:
    d = add_next_night(df)
    d = d[d["睡眠记录有效"]].copy()
    rows = []
    for g, sub in d.groupby("星期", observed=True):
        deep, lo, hi, n = boot_mean_ci(sub["深睡比例"])
        dur, dlo, dhi, _ = boot_mean_ci(sub["夜间总睡眠"])
        mid, _, _, _ = boot_mean_ci(sub["睡眠中点偏移"])
        rows.append(
            {
                "星期": g,
                "天数": n,
                "夜间总睡眠(h)": round(dur, 2),
                "深睡比例(%)": round(deep, 2),
                "深睡95%CI下": round(lo, 2),
                "深睡95%CI上": round(hi, 2),
                "睡眠中点(距18:00h)": round(mid, 2),
            }
        )
    order = list(config.WEEKDAYS.values())
    table = pd.DataFrame(rows)
    table["_o"] = table["星期"].map({v: i for i, v in enumerate(order)})
    return table.sort_values("_o").drop(columns="_o").reset_index(drop=True)


# --------------------------------------------------------------------------
# 5. 相关矩阵（成对完整观测）
# --------------------------------------------------------------------------
CORR_COLS = ["夜间总睡眠", "深睡比例", "睡眠效率", "清醒时长", "午睡时长",
             "总步数", "活动消耗", "平均心率", "静息心率", "平均血氧", "压力指数", "睡眠中点偏移"]


def correlation_table(df: pd.DataFrame) -> pd.DataFrame:
    d = df[df["睡眠记录有效"]][CORR_COLS].apply(pd.to_numeric, errors="coerce")
    corr = d.corr(method="pearson", min_periods=30).round(2)
    corr.index.name = "指标"
    return corr


# --------------------------------------------------------------------------
# 6. 滞后互相关：日间活动 → 第 k 天后的睡眠
# --------------------------------------------------------------------------
def lag_crosscorrelation(df: pd.DataFrame, max_lag: int = 2) -> pd.DataFrame:
    rows = []
    for k in range(max_lag + 1):
        shifted = df[["日期", "深睡比例", "睡眠效率"]].copy()
        shifted["日期"] = shifted["日期"] - pd.Timedelta(days=k)
        shifted = shifted.rename(columns={
            "深睡比例": f"深睡比例_lag{k}", "睡眠效率": f"睡眠效率_lag{k}"
        })
        m = df[["日期", "活动消耗", "记录条数", "睡眠记录有效"]].merge(shifted, on="日期", how="inner")
        m = m[m["睡眠记录有效"]]
        for target in ["深睡比例", "睡眠效率"]:
            r, lo, hi, n = spearman_ci(m["活动消耗"], m[f"{target}_lag{k}"])
            rows.append({
                "滞后": f"lag{k}" if k else "当天/当夜",
                "目标指标": target,
                "Spearman ρ": round(r, 3),
                "95%CI下": round(lo, 3),
                "95%CI上": round(hi, 3),
                "样本量": n,
            })
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# 7. 作息规律性：睡眠中点离散度、社交时差、SRI
# --------------------------------------------------------------------------
def sleep_regularity_index(path=config.RAW_SLEEP) -> tuple[float, int]:
    """睡眠规律性指数 SRI（Phillips et al., 2017 口径的 1 分钟分辨率实现）。

    做法：把每个夜晚映射到"18:00 起 24 小时"的分钟网格上，
    对任意两天统计同一时刻睡眠状态一致的比例，再对所有天对求平均。
    缺失夜晚按"整夜清醒"计入（与原始文献一致）。
    """
    intervals = parse_sleep_intervals(path)
    if intervals.empty:
        return float("nan"), 0
    grid = 24 * 60
    day_index = {d: i for i, d in enumerate(sorted(intervals["日期"].unique()))}
    mat = np.zeros((len(day_index), grid), dtype=np.int8)
    base = 18 * 60  # 以 18:00 为当天起点
    for _, row in intervals.iterrows():
        i = day_index[row["日期"]]
        s = row["开始"].hour * 60 + row["开始"].minute + base
        e = s + row["时长分钟"]
        s, e = int(s) % grid, int(e) % grid
        if s < e:
            mat[i, s:e] = 1
        else:  # 跨过 24:00 的片段
            mat[i, s:] = 1
            mat[i, :e] = 1
    a = mat.astype(np.int32)
    agree = (a @ a.T + (1 - a) @ (1 - a).T) / grid
    iu = np.triu_indices(len(day_index), k=1)
    sri = float(agree[iu].mean() * 100) if len(iu[0]) else float("nan")
    return sri, len(day_index)


def regularity_table(df: pd.DataFrame) -> pd.DataFrame:
    d = df[df["睡眠记录有效"]].copy()
    weekend = d["星期"].isin(config.WEEKEND)
    mid_wd, _, _, n_wd = boot_mean_ci(d.loc[~weekend, "睡眠中点偏移"])
    mid_we, _, _, n_we = boot_mean_ci(d.loc[weekend, "睡眠中点偏移"])
    sri, sri_days = sleep_regularity_index()

    rows = [
        ("睡眠中点标准差（小时）", round(float(d["睡眠中点偏移"].std()), 2), "离散度越大作息越不规律"),
        ("入睡时刻标准差（小时）", round(float(d["入睡偏移"].std()), 2), "相对 18:00 计算的连续时间"),
        ("工作日晚间睡眠中点", round(mid_wd, 2), f"n={n_wd}，数值为距 18:00 的小时数"),
        ("周末晚间睡眠中点", round(mid_we, 2), f"n={n_we}"),
        ("社交时差（小时）", round(abs(mid_we - mid_wd), 2), "周末与工作日睡眠中点之差，>1h 通常被认为偏大"),
        ("SRI 睡眠规律性指数", round(sri, 1) if sri == sri else np.nan, f"0–100，越高越规律；基于 {sri_days} 个夜晚"),
    ]
    return pd.DataFrame(rows, columns=["指标", "数值", "说明"])


# --------------------------------------------------------------------------
# 8. 汇总
# --------------------------------------------------------------------------
def run_all(df: pd.DataFrame) -> dict:
    from .dataset import coverage_table, normalize_flags

    df = normalize_flags(df)
    tables = {
        "coverage": coverage_table(df),
        "kpi": kpi_summary(df),
        "stage": stage_reference(df),
        "weekday": weekday_effect(df),
        "corr": correlation_table(df),
        "lag": lag_crosscorrelation(df),
        "regularity": regularity_table(df),
        "bedtime": bedtime_groups(df),
    }
    tables["nap"], nap_sum = nap_effect(df)
    tables["activity_quintile"], tables["activity_fixed"], act_sum = activity_effect(df)

    return {"tables": tables, "nap_summary": nap_sum, "activity_summary": act_sum}
