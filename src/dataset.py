"""把四个数据源拼成一张日粒度宽表，并算好派生指标。

与旧版最大的差别
----------------
旧版把缺失值全部用中位数填满，于是"没有数据的日子"被伪造成为"平均的一天"，
导致样本量虚增、方差被压缩、相关系数被系统性低估。

本版的处理原则：
    缺失就是缺失（NaN），另设 "有*数据" 标记列表示该列当天是否真实存在。
    需要可用样本的分析，自行 dropna() 或按标记过滤，而不是靠填充。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config
from .parse import load_health_detail, parse_heart, parse_sleep, parse_sport


# --------------------------------------------------------------------------
# 派生指标
# --------------------------------------------------------------------------
def _hhmm(ts: pd.Series) -> pd.Series:
    """时间戳列 → 'HH:MM' 字符串（缺失保持 NaN，不写 'NaT'）。"""
    out = ts.dt.strftime("%H:%M")
    return out.where(ts.notna(), np.nan)


def _midpoint_offset(ts: pd.Series) -> pd.Series:
    """睡眠中点 → 以 18:00 为原点的连续小时数。

    直接存"凌晨 2 点 = 2"会在 23:59→00:01 处发生跳变，无法做均值/标准差；
    以 18:00 为原点后，"22:30 入睡、06:30 起床" 的中点 02:30 记为 8.5 小时，
    数值上单调，可直接求均值、标准差、社交时差。
    """
    minutes = ts.dt.hour * 60 + ts.dt.minute + ts.dt.second / 60
    return ((minutes - 18 * 60) % (24 * 60)) / 60


def _fmt_offset(hours: pd.Series) -> pd.Series:
    """以 18:00 为原点的小时数 → 'HH:MM' 显示值。"""
    total = (18 * 60 + hours * 60) % (24 * 60)
    hh = np.floor(total / 60)
    mm = np.floor(total % 60)
    return pd.Series(
        [f"{int(h):02d}:{int(m):02d}" if pd.notna(v) else np.nan for h, m, v in zip(hh, mm, hours)],
        index=hours.index,
    )


def add_derived(df: pd.DataFrame) -> pd.DataFrame:
    """基于已有列计算派生指标（全部为向量化运算）。"""
    df = df.copy()

    # ---- 数据可信性清理：只把可疑值标记为缺失，绝不填充 ----
    # 活动消耗恒为 0 说明设备当天未佩戴/未同步（静息代谢不可能为 0），按缺失处理
    df.loc[df["活动消耗"] <= 0, "活动消耗"] = np.nan
    # 导出当天（白天导出）日间数据不完整：只保留其睡眠记录
    partial = df["日期"].isin(pd.to_datetime(config.PARTIAL_DATES))
    if partial.any():
        for c in ["总步数", "总时长", "基础代谢", "静息心率", "平均血氧", "最低血氧",
                  "压力指数", "平均心率", "最小心率", "最大心率", "记录条数"]:
            if c in df.columns:
                df.loc[partial, c] = np.nan
        print(f"[i] {int(partial.sum())} 天为导出当日，日间指标置空：{config.PARTIAL_DATES}")

    night_min = df["REM时长"] + df["浅睡时长"] + df["深睡时长"]
    df["夜间总睡眠"] = (night_min / 60).round(2)

    window = (df["起床时刻"] - df["入睡时刻"]).dt.total_seconds() / 60
    df["在床时间"] = window.round(1)
    df["睡眠片段数"] = df["睡眠片段数"].astype("Int64")

    # 睡眠效率 = (睡眠窗口 - 清醒时长) / 睡眠窗口
    # 注意：睡眠窗口取自首段入睡到末段起床，**不含入睡潜伏期**，
    # 因此不能与临床"睡眠效率 < 85% = 失眠"的口径直接比较。
    with np.errstate(divide="ignore", invalid="ignore"):
        eff = (df["在床时间"] - df["清醒时长"]) / df["在床时间"] * 100
    df["睡眠效率"] = eff.round(2)

    for src, dst in [("深睡时长", "深睡比例"), ("浅睡时长", "浅睡比例"), ("REM时长", "快速眼动比例")]:
        with np.errstate(divide="ignore", invalid="ignore"):
            df[dst] = (df[src] / night_min * 100).round(2)

    # 1=有午睡，0=无午睡，空=当天无睡眠数据（不要用 0 代表缺失）
    df["是否午睡"] = (df["午睡时长"] > 0).astype("Int64")
    df.loc[df["午睡时长"].isna(), "是否午睡"] = pd.NA

    mid = df["入睡时刻"] + (df["起床时刻"] - df["入睡时刻"]) / 2
    df["睡眠中点偏移"] = _midpoint_offset(mid).round(2)
    df["入睡偏移"] = _midpoint_offset(df["入睡时刻"]).round(2)
    df["睡眠中点"] = _fmt_offset(df["睡眠中点偏移"])
    df["入睡时间"] = _hhmm(df["入睡时刻"])
    df["起床时间"] = _hhmm(df["起床时刻"])

    # 睡眠窗口合理性：华为对"未识别到有效睡眠区间"的日子会写入 23:59 哨兵值，
    # 这类夜晚的起止时刻与中点是垃圾值，必须置空，避免污染时间类指标。
    window_ok = df["在床时间"].between(120, 900) & (df["在床时间"] != 1440)
    sentinel = (df["入睡时间"] == config.TIME_SENTINEL) | (df["起床时间"] == config.TIME_SENTINEL)
    keep_time = window_ok & ~sentinel
    for col in ["入睡时间", "起床时间", "睡眠中点", "入睡偏移", "睡眠中点偏移"]:
        df.loc[~keep_time, col] = np.nan

    # 全天总消耗：华为 App 里另有独立总量口径，本项目导出中未包含，
    # 这里按 基础代谢 + 活动消耗 派生，**仅作参考列**，不进入统计分析（见 docs/METHODS.md）。
    df["全天总消耗"] = (df["基础代谢"] + df["活动消耗"]).round(1)

    df["星期"] = df["日期"].dt.weekday.map(config.WEEKDAYS)

    # ---- 数据质量标记 ----
    df["有睡眠数据"] = df["夜间总睡眠"].notna()
    df["有运动数据"] = df["总步数"].notna()
    df["有卡路里数据"] = df["活动消耗"].notna()
    df["有心率数据"] = df["平均心率"].notna()
    df["健康详情数据"] = df["静息心率"].notna() | df["平均血氧"].notna()

    # 有效夜间：时长合理、无哨兵时刻、清醒不超窗口
    df["睡眠记录有效"] = (
        df["有睡眠数据"]
        & keep_time
        & df["夜间总睡眠"].between(3, 14)
        & (df["清醒时长"] <= df["在床时间"])
    )
    return df


# --------------------------------------------------------------------------
# 组装
# --------------------------------------------------------------------------
def build_merged() -> pd.DataFrame:
    """四个数据源 outer join → 未清洗的宽表（保留 NaN）。"""
    print("[1/4] 解析睡眠明细 …")
    sleep = parse_sleep()
    print(f"      {len(sleep)} 天有睡眠记录")

    print("[2/4] 解析运动明细 …")
    sport = parse_sport()
    print(f"      {len(sport)} 天有运动记录")

    print("[3/4] 解析心率明细 …")
    heart = parse_heart()
    print(f"      {len(heart)} 天有心率记录")

    print("[4/4] 读取健康明细（卡路里/静息心率/血氧/压力）…")
    detail = load_health_detail()
    if not detail.empty:
        print(f"      {len(detail)} 天有代谢与生理指标")

    frames = [f for f in (sleep, sport, heart, detail) if not f.empty]
    if not frames:
        raise RuntimeError("没有任何数据源可解析，请检查 data/raw 或环境变量 HH_RAW_DIR")

    df = frames[0]
    for other in frames[1:]:
        df = df.merge(other, on="日期", how="outer")
    return df.sort_values("日期").reset_index(drop=True)


def build_cleaned() -> pd.DataFrame:
    """生成最终分析用宽表：补齐列、计算派生指标、保持列顺序。"""
    merged = build_merged()
    df = add_derived(merged)

    for col in config.EXTRA_COLS:
        if col not in df.columns:
            df[col] = np.nan

    ordered = ["日期"] + [c for c in config.BASE_COLS if c != "日期"] + list(config.EXTRA_COLS)
    df = df[ordered].rename(columns={"日期": "日期"})
    return df


def write_csvs(df: pd.DataFrame) -> None:
    """写盘：日期统一 YYYY-MM-DD 字符串，UTF-8 BOM + LF，便于 Excel/MySQL 读取。"""
    config.ensure_dirs()
    out = df.copy()
    out["日期"] = pd.to_datetime(out["日期"]).dt.strftime(config.DATE_FMT)

    # 布尔列统一写成 1/0，避免 CSV 里出现 True/False 导致 MySQL TINYINT 导入报错
    for col in out.columns:
        if str(out[col].dtype) in ("bool", "boolean"):
            out[col] = out[col].astype("Int64")

    # 未清洗宽表：只保留原始合并结果，方便对照"清洗前后差异"
    base = out[[c for c in config.BASE_COLS if c in out.columns]].copy()
    base.to_csv(config.MERGED_CSV, index=False, encoding="utf-8-sig", lineterminator="\n")

    out.to_csv(config.CLEANED_CSV, index=False, encoding="utf-8-sig", lineterminator="\n")
    print(f"[ok] 写出 {config.MERGED_CSV.name}（{len(base)} 行）")
    print(f"[ok] 写出 {config.CLEANED_CSV.name}（{len(out)} 行，{len(out.columns)} 列）")


FLAG_COLS = ["有睡眠数据", "有运动数据", "有卡路里数据", "有心率数据", "健康详情数据", "睡眠记录有效"]


def normalize_flags(df: pd.DataFrame) -> pd.DataFrame:
    """把标记列统一成 bool。

    CSV 里为了兼容 MySQL TINYINT，标记列写的是 1/0；重新读回来之后需要还原成 bool，
    否则 `df[df["睡眠记录有效"]]` 会把 0/1 当成列名去索引而报错。
    """
    df = df.copy()
    for col in FLAG_COLS:
        if col in df.columns:
            df[col] = df[col].fillna(0).astype(bool)
    return df


def coverage_table(df: pd.DataFrame) -> pd.DataFrame:
    """各数据源的真实覆盖情况 —— 这是本项目最重要的一张"体检表"。"""
    n = len(df)
    rows = [
        ("日期范围", "", f"{df['日期'].min():%Y-%m-%d} ~ {df['日期'].max():%Y-%m-%d}", ""),
        ("日历天数", "", n, ""),
        ("睡眠记录", "夜间总睡眠", int(df["夜间总睡眠"].notna().sum()), "夜间分期缺失的日子不再伪造"),
        ("睡眠记录有效", "睡眠记录有效", int(df["睡眠记录有效"].sum()), "3h ≤ 睡眠 ≤ 14h 且窗口合理"),
        ("运动记录", "总步数", int(df["总步数"].notna().sum()), "来自 sport_health_detail.json"),
        ("心率记录", "平均心率", int(df["平均心率"].notna().sum()), "来自 heart_health_detail.json"),
        ("活动消耗", "活动消耗", int(df["活动消耗"].notna().sum()), "当日累计值取 max"),
        ("基础代谢", "基础代谢", int(df["基础代谢"].notna().sum()), "导出中仅部分日期有该记录"),
        ("静息心率", "静息心率", int(df["静息心率"].notna().sum()), "每日多次测量取均值"),
        ("血氧", "平均血氧", int(df["平均血氧"].notna().sum()), "含日间点测，非纯夜间"),
        ("压力指数", "压力指数", int(df["压力指数"].notna().sum()), "每日多次测量取均值"),
    ]
    cov = pd.DataFrame(rows, columns=["指标", "字段", "覆盖天数/取值", "说明"])
    cov["覆盖率"] = [
        "" if not isinstance(v, int) else f"{v / n:.0%}" for v in cov["覆盖天数/取值"]
    ]
    return cov
