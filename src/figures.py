"""图表生成：用 Pillow 直接绘制，避免引入 matplotlib（安装体积大、离线环境易失败）。

所有图都遵守同一套版式：
    标题 + 副标题（一句话结论） + 坐标区 + 脚注（数据口径与样本量）。
颜色语义固定：蓝色 = 主指标，橙色 = 对照/提醒，灰色 = 网格与辅助信息。
"""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageFont

from . import config

# --------------------------------------------------------------------------
# 视觉规范
# --------------------------------------------------------------------------
W, H = 1200, 680
BG = (255, 255, 255)
INK = (31, 42, 55)
MUTED = (107, 114, 128)
GRID = (229, 231, 235)
BLUE = (37, 99, 235)
BLUE_L = (191, 219, 254)
ORANGE = (234, 88, 12)
ORANGE_L = (253, 216, 170)
GREEN = (16, 185, 129)
GRAY_BAR = (209, 213, 219)

_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
]


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    order = _FONT_CANDIDATES[::-1] if bold else _FONT_CANDIDATES
    for path in order:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _text(draw, xy, s, size=18, color=INK, anchor="la", bold=False):
    draw.text(xy, s, font=_font(size, bold), fill=color, anchor=anchor)


def _header(draw, title: str, subtitle: str):
    _text(draw, (60, 38), title, 30, INK, bold=True)
    _text(draw, (60, 82), subtitle, 18, MUTED)


def _footer(draw, note: str):
    _text(draw, (60, H - 34), note, 15, MUTED)


def _fmt_time(offset_hours: float) -> str:
    """距 18:00 的小时数 → 时钟显示。"""
    total = (18 * 60 + offset_hours * 60) % (24 * 60)
    return f"{int(total // 60):02d}:{int(total % 60):02d}"


# --------------------------------------------------------------------------
# 图 1：数据覆盖时间轴
# --------------------------------------------------------------------------
def fig_coverage(df: pd.DataFrame, path):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    _header(d, "数据覆盖时间轴", "每一列代表一天：有色块 = 当天有该来源的真实记录，空白 = 缺失（本版不再填充）")

    items = [
        ("睡眠分期", "夜间总睡眠", BLUE),
        ("有效夜间", "睡眠记录有效", GREEN),
        ("步数", "总步数", BLUE_L),
        ("心率", "平均心率", BLUE_L),
        ("活动消耗", "活动消耗", BLUE_L),
        ("静息心率", "静息心率", ORANGE_L),
        ("血氧", "平均血氧", ORANGE_L),
        ("压力", "压力指数", ORANGE_L),
    ]
    n_days = len(df)
    left, right = 200, W - 60
    top = 150
    row_h = 42
    cw = (right - left) / n_days

    # 月份刻度
    start = df["日期"].iloc[0]
    for m in pd.period_range(start, df["日期"].iloc[-1], freq="M"):
        mask = (df["日期"].dt.year == m.year) & (df["日期"].dt.month == m.month)
        pos = df.index[mask]
        if len(pos) == 0:
            continue
        x = left + pos[0] * cw
        d.line([(x, top - 18), (x, H - 90)], fill=GRID, width=1)
        _text(d, (x + 3, H - 84), f"{m.month}月", 14, MUTED)

    for r, (label, col, color) in enumerate(items):
        y = top + r * row_h
        _text(d, (left - 16, y + 10), label, 17, INK, anchor="ra")
        if col not in df.columns:
            continue
        series = df[col]
        if str(series.dtype) in ("bool", "boolean"):
            vals = series.fillna(False).astype(bool).to_numpy()
        else:
            vals = series.notna().to_numpy()
        x0 = left
        for i, has in enumerate(vals):
            if has:
                d.rectangle([x0 + i * cw, y + 4, x0 + (i + 1) * cw - 0.4, y + row_h - 12], fill=color)
        fill_rate = vals.mean()
        _text(d, (right + 8, y + 10), f"{fill_rate:.0%}", 15, MUTED)

    _text(d, (right + 8, top - 32), "覆盖率", 15, MUTED)
    _footer(d, "数据来源：华为隐私中心导出（2025-05-18 ~ 2026-03-24）。睡眠从 2025-06-20 才开始有记录，"
                "此前 33 天在旧版中用中位数伪造，本版保留为缺失。")
    img.save(path)


# --------------------------------------------------------------------------
# 图 2/3/4：分箱均值 + 置信区间
# --------------------------------------------------------------------------
def _nice_ticks(vmin: float, vmax: float, target: int = 6):
    """把任意区间扩成"好看"的刻度：步长取 1/2/2.5/5×10^k。"""
    span = max(vmax - vmin, 1e-9)
    mag = 10 ** np.floor(np.log10(span / target))
    step = mag * 10
    for m in (1, 2, 2.5, 5, 10):
        step = m * mag
        if span / step <= target:
            break
    lo = np.floor(vmin / step) * step
    hi = np.ceil(vmax / step) * step
    return lo, hi, step


def _ci_bar_chart(path, title, subtitle, labels, values, lo, hi, ns, footer,
                  color=BLUE, ylabel="", highlight=None, sublabels=None):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    _header(d, title, subtitle)

    left, right, top, bottom = 110, W - 70, 175, H - 150
    vals = np.array(values, dtype=float)
    lows = np.array(lo, dtype=float)
    highs = np.array(hi, dtype=float)
    ok = ~np.isnan(vals)
    ref = np.concatenate([vals[ok], lows[ok], highs[ok]]) if ok.any() else np.array([0.0, 1.0])
    pad = (float(np.max(ref)) - float(np.min(ref))) * 0.15
    vmin, vmax, step_v = _nice_ticks(float(np.min(ref)) - pad, float(np.max(ref)) + pad)

    def y_of(v):
        return bottom - (v - vmin) / (vmax - vmin) * (bottom - top)

    _text(d, (left - 12, top - 40), ylabel, 15, MUTED, anchor="rm")
    if vmin > 0:
        _text(d, (left + 2, top - 40), f"（纵轴自 {vmin:g} 起，非 0 起点）", 14, MUTED)

    for t in np.arange(vmin, vmax + 1e-9, step_v):
        y = y_of(t)
        d.line([(left, y), (right, y)], fill=GRID, width=1)
        _text(d, (left - 12, y), f"{t:.1f}", 15, MUTED, anchor="rm")

    n = len(labels)
    step = (right - left) / n
    bw = step * 0.5
    for i, lab in enumerate(labels):
        cx = left + step * (i + 0.5)
        _text(d, (cx, bottom + 14), lab, 17, INK, anchor="ma", bold=True)
        if sublabels:
            _text(d, (cx, bottom + 40), sublabels[i], 14, MUTED, anchor="ma")
        _text(d, (cx, bottom + 66), f"n={ns[i]}", 14, MUTED, anchor="ma")
        if not ok[i]:
            continue
        c = highlight[i] if highlight else color
        d.rectangle([cx - bw / 2, y_of(vals[i]), cx + bw / 2, bottom], fill=c)
        if not np.isnan(lows[i]):
            d.line([(cx, y_of(lows[i])), (cx, y_of(highs[i]))], fill=INK, width=2)
            for yv in (y_of(lows[i]), y_of(highs[i])):
                d.line([(cx - 9, yv), (cx + 9, yv)], fill=INK, width=2)
            top_y = y_of(highs[i])
        else:
            top_y = y_of(vals[i])
        _text(d, (cx, top_y - 12), f"{vals[i]:.1f}", 18, INK, anchor="mb", bold=True)

    d.line([(left, bottom), (right, bottom)], fill=INK, width=2)
    _footer(d, footer)
    img.save(path)


def fig_activity_quintile(table: pd.DataFrame, path, summary: dict):
    _ci_bar_chart(
        path,
        "日间活动量 vs 次晚深睡比例（等频五分位）",
        "把有效夜间按当天活动消耗等分成五组，每组样本量均衡；误差线为 bootstrap 95% 置信区间",
        table["活动五分位"].tolist(),
        table["次晚深睡比例(%)"].tolist(),
        table["深睡95%CI下"].tolist(),
        table["深睡95%CI上"].tolist(),
        table["天数"].tolist(),
        f"Spearman ρ = {summary['r']:+.3f}（95%CI {summary['r_lo']:+.3f} ~ {summary['r_hi']:+.3f}，n={summary['n']}）"
        f"；控制佩戴时长与星期后每 100 kcal 效应 {summary['per100']:+.2f} 个百分点"
        f"（95%CI {summary['per100_lo']:+.2f} ~ {summary['per100_hi']:+.2f}，跨 0 即不显著）。",
        ylabel="深睡比例 %",
        sublabels=[f"{v} kcal" for v in table["活动消耗区间"]],
    )


def fig_nap_quintile(table: pd.DataFrame, path, summary: dict):
    _ci_bar_chart(
        path,
        "午睡时长 vs 次晚睡眠效率",
        "分六组（含无午睡组）；误差线为 bootstrap 95% 置信区间",
        table["午睡分组"].tolist(),
        table["次晚睡眠效率(%)"].tolist(),
        table["95%CI下"].tolist(),
        table["95%CI上"].tolist(),
        table["天数"].tolist(),
        f"Spearman ρ = {summary['r']:+.3f}（95%CI {summary['r_lo']:+.3f} ~ {summary['r_hi']:+.3f}，n={summary['n']}）"
        f"；控制星期后斜率 {summary['coef']:+.4f} 个百分点/分钟（95%CI {summary['coef_lo']:+.4f} ~ {summary['coef_hi']:+.4f}）。",
        ylabel="睡眠效率 %",
        highlight=[BLUE] + [GRAY_BAR] * (len(table) - 1),
    )


def fig_weekday(table: pd.DataFrame, path):
    n_total = int(table["天数"].sum())
    _ci_bar_chart(
        path,
        "各星期的深睡比例",
        "误差线为 bootstrap 95% 置信区间；区间大面积重叠说明周内差异不足以支撑'周末补觉'的判断",
        table["星期"].tolist(),
        table["深睡比例(%)"].tolist(),
        table["深睡95%CI下"].tolist(),
        table["深睡95%CI上"].tolist(),
        table["天数"].tolist(),
        f"样本为有效夜间（n={n_total}）。社交时差为 0.05 小时，作息高度规律，因此周内差异本就应该很小。",
        ylabel="深睡比例 %",
    )


# --------------------------------------------------------------------------
# 图 5：睡眠中点时间序列（规律性）
# --------------------------------------------------------------------------
def fig_regularity(df: pd.DataFrame, path, reg: pd.DataFrame):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    _header(d, "入睡时刻与睡眠中点：作息规律性",
            "每个点是一晚；橙色为周末。点越集中，作息越规律")

    d_sub = df[df["睡眠记录有效"] & df["睡眠中点偏移"].notna()]
    left, right, top, bottom = 130, W - 60, 160, H - 130
    ys = d_sub["睡眠中点偏移"].to_numpy(float)
    ymin, ymax = np.floor(ys.min()) - 0.5, np.ceil(ys.max()) + 0.5
    xs = (d_sub["日期"] - d_sub["日期"].min()).dt.days.to_numpy(float)
    xmax = xs.max() or 1

    def px(x):
        return left + x / xmax * (right - left)

    def py(y):
        return bottom - (y - ymin) / (ymax - ymin) * (bottom - top)

    for t in np.arange(np.ceil(ymin), np.floor(ymax) + 0.1, 1.0):
        y = py(t)
        d.line([(left, y), (right, y)], fill=GRID, width=1)
        _text(d, (left - 12, y), _fmt_time(t), 15, MUTED, anchor="rm")

    weekend = d_sub["星期"].isin(config.WEEKEND).to_numpy()
    for x, y, we in zip(xs, ys, weekend):
        c = ORANGE if we else BLUE
        d.ellipse([px(x) - 4, py(y) - 4, px(x) + 4, py(y) + 4], fill=c)

    # 月份刻度
    start = d_sub["日期"].min()
    for m in pd.period_range(start, d_sub["日期"].max(), freq="M"):
        mask = (d_sub["日期"].dt.year == m.year) & (d_sub["日期"].dt.month == m.month)
        if not mask.any():
            continue
        x = px((d_sub.loc[mask, "日期"].min() - start).days)
        d.line([(x, top - 10), (x, bottom)], fill=GRID, width=1)
        _text(d, (x + 3, bottom + 8), f"{m.month}月", 14, MUTED)

    d.line([(left, bottom), (right, bottom)], fill=INK, width=2)

    # 图例
    d.ellipse([right - 190, top - 34, right - 182, top - 26], fill=BLUE)
    _text(d, (right - 174, top - 40), "工作日", 15, MUTED)
    d.ellipse([right - 90, top - 34, right - 82, top - 26], fill=ORANGE)
    _text(d, (right - 74, top - 40), "周末", 15, MUTED)

    sri = float(reg.loc[reg["指标"] == "SRI 睡眠规律性指数", "数值"].iloc[0])
    sd = float(reg.loc[reg["指标"] == "睡眠中点标准差（小时）", "数值"].iloc[0])
    _footer(d, f"SRI = {sri:.1f}/100；睡眠中点标准差 {sd:.2f} 小时；纵轴为睡眠中点（时钟）。")
    img.save(path)


# --------------------------------------------------------------------------
# 图 6：睡眠分期结构 vs 参考区间
# --------------------------------------------------------------------------
def fig_stage(table: pd.DataFrame, path):
    img = Image.new("RGB", (W, 620), BG)
    d = ImageDraw.Draw(img)
    _header(d, "睡眠分期结构 vs 成人参考区间",
            "灰带为参考范围；深睡偏多、REM 偏少是本期数据的稳定特征（注意设备算法与 PSG 口径差异）")

    left, right, top, bottom = 130, W - 90, 170, 470
    labels = table["分期"].tolist()
    means = table["本人均值(%)"].to_numpy(float)
    refs = {"深睡比例": (13, 23), "快速眼动比例": (20, 25), "浅睡比例": (45, 60)}
    vmax = max(means.max(), 60) * 1.25

    def py(v):
        return bottom - v / vmax * (bottom - top)

    for t in np.arange(0, vmax, 10):
        d.line([(left, py(t)), (right, py(t))], fill=GRID, width=1)
        _text(d, (left - 12, py(t)), f"{t:.0f}%", 15, MUTED, anchor="rm")

    step = (right - left) / len(labels)
    bw = step * 0.4
    for i, (lab, m) in enumerate(zip(labels, means)):
        cx = left + step * (i + 0.5)
        lo, hi = refs[lab]
        d.rectangle([cx - bw * 1.25, py(hi), cx + bw * 1.25, py(lo)], fill=(243, 244, 246))
        d.rectangle([cx - bw / 2, py(m), cx + bw / 2, bottom], fill=BLUE)
        _text(d, (cx, py(m) - 12), f"{m:.1f}", 20, INK, anchor="mb", bold=True)
        _text(d, (cx, bottom + 12), lab, 17, INK, anchor="ma")
        _text(d, (cx, bottom + 38), f"参考 {lo}–{hi}%", 15, MUTED, anchor="ma")

    _footer(d, "参考区间用于对照，不构成诊断；可穿戴设备的分期算法与多导睡眠图（PSG）并非同一口径。")
    img.save(path)


# --------------------------------------------------------------------------
def make_all(df: pd.DataFrame, res: dict) -> None:
    config.ensure_dirs()
    out = config.IMAGES_DIR
    tables = res["tables"]
    fig_coverage(df, out / "fig_01_data_coverage.png")
    fig_activity_quintile(tables["activity_quintile"], out / "fig_02_activity_vs_deep_sleep.png", res["activity_summary"])
    fig_nap_quintile(tables["nap"], out / "fig_03_nap_vs_sleep_efficiency.png", res["nap_summary"])
    fig_weekday(tables["weekday"], out / "fig_04_weekday_deep_sleep.png")
    fig_regularity(df, out / "fig_05_sleep_regularity.png", tables["regularity"])
    fig_stage(tables["stage"], out / "fig_06_sleep_stage_reference.png")
    print(f"      已输出 6 张图 → {out}")
