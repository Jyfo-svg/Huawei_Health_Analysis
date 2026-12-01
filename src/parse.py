"""原始 JSON → 每日聚合表的解析层。

三个原始文件（sleep / heart / sport）来自华为运动健康 App 的"健康明细数据"导出；
卡路里、静息心率、血氧、压力来自隐私中心另一个导出目录（体积约 200MB）。

解析层的职责只有一件事：把**毫秒时间戳 + 分片**还原成**每日聚合值**，
不做任何填补、不做任何平滑，缺失就留 NaN，把"是否可信"的判断交给下游。
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import config


# --------------------------------------------------------------------------
# 工具
# --------------------------------------------------------------------------
def _local_date(ts_ms: int) -> pd.Timestamp:
    """毫秒时间戳 → 东八区当日 00:00（pandas Timestamp，便于后续向量化）。"""
    dt = datetime.fromtimestamp(ts_ms / 1000, tz=config.TZ)
    return pd.Timestamp(dt.date())


def _local_dt(ts_ms: int) -> pd.Timestamp:
    """毫秒时间戳 → 东八区带时区的完整时刻。"""
    return pd.Timestamp(datetime.fromtimestamp(ts_ms / 1000, tz=config.TZ)).tz_localize(None)


def _load(path: Path) -> list:
    """读取华为导出的 JSON 数组；文件缺失时返回空列表并给出提示。"""
    path = Path(path)
    if not path.exists():
        print(f"[warn] 未找到原始文件：{path}")
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# --------------------------------------------------------------------------
# 睡眠
# --------------------------------------------------------------------------
def parse_sleep(path: Path = config.RAW_SLEEP) -> pd.DataFrame:
    """解析睡眠明细。

    归属规则（与华为 App 的日视图一致）
    ------------------------------------
    - 夜间分期（深/浅/REM/清醒）：按**结束时间**归属日期。
      凌晨 02:00 结束的那段睡眠属于"当天夜里"，即日期 = 起床日。
    - 午睡：按**开始时间**归属日期。

    返回列
    ------
    日期, 快速眼动时长, 浅睡时长, 深睡时长, 清醒时长, 午睡时长 (分钟),
    入睡时刻, 起床时刻 (Timestamp), 睡眠片段数
    """
    raw = _load(path)

    stage_min: dict[pd.Timestamp, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    noon_min: dict[pd.Timestamp, float] = defaultdict(float)
    first_start: dict[pd.Timestamp, int] = {}
    last_end: dict[pd.Timestamp, int] = {}
    n_seg: Counter = Counter()

    for rec in raw:
        for sp in rec.get("samplePoints") or []:
            key = sp.get("key")
            if key != config.NOON_KEY and key not in config.NIGHT_KEYS:
                continue
            start, end = sp.get("startTime"), sp.get("endTime")
            if not start or not end or end <= start:
                continue
            minutes = (end - start) / 60_000

            if key == config.NOON_KEY:
                noon_min[_local_date(start)] += minutes
            else:
                day = _local_date(end)
                stage_min[day][key] += minutes
                n_seg[day] += 1
                first_start[day] = min(first_start.get(day, start), start)
                last_end[day] = max(last_end.get(day, end), end)

    days = sorted(set(stage_min) | set(noon_min))
    rows = []
    for day in days:
        st = stage_min.get(day, {})
        night_ok = bool(st)
        rows.append(
            {
                "日期": day,
                "REM时长": st.get("PROFESSIONAL_SLEEP_DREAM", float("nan")) if night_ok else float("nan"),
                "浅睡时长": st.get("PROFESSIONAL_SLEEP_SHALLOW", float("nan")) if night_ok else float("nan"),
                "深睡时长": st.get("PROFESSIONAL_SLEEP_DEEP", float("nan")) if night_ok else float("nan"),
                "清醒时长": st.get("PROFESSIONAL_SLEEP_WAKE", 0.0) if night_ok else float("nan"),
                "午睡时长": noon_min.get(day, 0.0),
                "入睡时刻": _local_dt(first_start[day]) if night_ok else pd.NaT,
                "起床时刻": _local_dt(last_end[day]) if night_ok else pd.NaT,
                "睡眠片段数": n_seg.get(day, 0),
            }
        )

    df = pd.DataFrame(rows)
    if df.empty:
        return df
    # 午睡口径：当日没有午睡记录时记 0 分钟（"没睡午觉"是有效信息，不等于缺失）。
    # 只有整日完全没有睡眠数据时，夜间各列才是 NaN。
    df["午睡时长"] = df["午睡时长"].astype(float)
    return df.sort_values("日期").reset_index(drop=True)


def parse_sleep_intervals(path: Path = config.RAW_SLEEP) -> pd.DataFrame:
    """夜间"睡着"区间（深睡/浅睡/REM，不含清醒与午睡），供 SRI 计算使用。

    返回列：日期（起床日）, 开始, 结束, 时长分钟
    """
    raw = _load(path)
    rows = []
    asleep_keys = {"PROFESSIONAL_SLEEP_DREAM", "PROFESSIONAL_SLEEP_SHALLOW", "PROFESSIONAL_SLEEP_DEEP"}
    for rec in raw:
        for sp in rec.get("samplePoints") or []:
            if sp.get("key") not in asleep_keys:
                continue
            start, end = sp.get("startTime"), sp.get("endTime")
            if not start or not end or end <= start:
                continue
            rows.append(
                {
                    "日期": _local_date(end),
                    "开始": _local_dt(start),
                    "结束": _local_dt(end),
                    "时长分钟": (end - start) / 60_000,
                }
            )
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# 运动（步数 / 运动时长）
# --------------------------------------------------------------------------
def parse_sport(path: Path = config.RAW_SPORT) -> pd.DataFrame:
    """解析运动明细 → 日期, 总步数, 总时长(分钟)。"""
    raw = _load(path)
    rows = []
    for day_rec in raw:
        day_str = str(day_rec.get("recordDay", ""))
        if len(day_str) != 8:
            continue
        day = pd.Timestamp(f"{day_str[:4]}-{day_str[4:6]}-{day_str[6:]}")
        steps = duration = 0
        for entry in day_rec.get("sportDataUserData") or []:
            for info in entry.get("sportBasicInfos") or []:
                steps += info.get("steps") or 0
                duration += info.get("duration") or 0
        rows.append({"日期": day, "总步数": float(steps), "总时长": float(duration)})
    df = pd.DataFrame(rows)
    return df.sort_values("日期").reset_index(drop=True) if not df.empty else df


# --------------------------------------------------------------------------
# 心率
# --------------------------------------------------------------------------
def parse_heart(path: Path = config.RAW_HEART) -> pd.DataFrame:
    """解析动态心率明细 → 日期, 平均心率, 最小心率, 最大心率, 记录条数。"""
    raw = _load(path)
    days: dict[pd.Timestamp, list[int]] = defaultdict(list)
    for rec in raw:
        for sp in rec.get("samplePoints") or []:
            if sp.get("key") != "DYNAMIC_HEART_RATE":
                continue
            try:
                bpm = json.loads(sp.get("value") or "{}").get("bpm")
            except (json.JSONDecodeError, AttributeError):
                continue
            if bpm is None:
                continue
            days[_local_date(sp["startTime"])].append(int(bpm))

    rows = [
        {
            "日期": day,
            "平均心率": round(sum(v) / len(v), 2),
            "最小心率": float(min(v)),
            "最大心率": float(max(v)),
            "记录条数": float(len(v)),
        }
        for day, v in days.items()
    ]
    df = pd.DataFrame(rows)
    return df.sort_values("日期").reset_index(drop=True) if not df.empty else df


# --------------------------------------------------------------------------
# 健康明细导出（卡路里 / 静息心率 / 血氧 / 压力）
# --------------------------------------------------------------------------
_EXPORT_TYPES = {500018, 300002, 500024, 16, 400021, 11}


def parse_health_detail(export_dir: Path = config.EXPORT_DIR) -> pd.DataFrame:
    """从 "Health detail data & description" 目录抽取每日代谢、静息心率、血氧、压力。

    关键口径
    --------
    - 活动消耗（type 300002, calorieUserValue）是**当日累计值**，同一天会有多条重复快照，
      必须取 max（末值），取 sum 会翻好几倍；
    - 基础代谢（type 500018）单位是千分之一千卡，需 /1000；
    - 静息心率 / 血氧 / 压力是当日多点测量，取均值。

    返回列：日期, 基础代谢, 活动消耗, 静息心率, 平均血氧, 最低血氧, 压力指数
    """
    export_dir = Path(export_dir)
    files = sorted(
        f for f in export_dir.glob("health detail data*.json") if f.is_file()
    ) if export_dir.exists() else []
    if not files:
        print(f"[warn] 未找到健康明细导出目录：{export_dir}（将回退到缓存）")
        return pd.DataFrame()

    basal: dict[pd.Timestamp, float] = {}
    active: dict[pd.Timestamp, float] = {}
    rhr: dict[pd.Timestamp, list[float]] = defaultdict(list)
    spo2: dict[pd.Timestamp, list[float]] = defaultdict(list)
    stress: dict[pd.Timestamp, list[float]] = defaultdict(list)

    for f in files:
        raw = _load(f)
        for rec in raw:
            rtype = rec.get("type")
            if rtype not in _EXPORT_TYPES:
                continue
            for sp in rec.get("samplePoints") or []:
                try:
                    val = json.loads(sp.get("value") or "{}")
                except (json.JSONDecodeError, TypeError):
                    continue
                day = _local_date(sp["startTime"])
                if rtype == 500018:  # 基础代谢
                    v = val.get("basalMetabolism")
                    if v is not None:
                        basal[day] = v / 1000.0
                elif rtype == 300002:  # 活动消耗（当日累计，取 max）
                    v = val.get("calorieUserValue")
                    if v is not None:
                        active[day] = max(active.get(day, 0.0), v / 1000.0)
                elif rtype == 500024:  # 静息心率
                    v = val.get("restBpm")
                    if v is not None:
                        rhr[day].append(float(v))
                elif rtype in (16, 400021):  # 血氧
                    v = val.get("avgSaturation") or val.get("spo2")
                    if v is not None:
                        spo2[day].append(float(v))
                elif rtype == 11:  # 压力
                    v = val.get("score")
                    if v is not None:
                        stress[day].append(float(v))

    days = sorted(set(basal) | set(active) | set(rhr) | set(spo2) | set(stress))
    rows = []
    for day in days:
        s = spo2.get(day) or []
        rows.append(
            {
                "日期": day,
                "基础代谢": round(basal[day], 1) if day in basal else float("nan"),
                "活动消耗": round(active[day], 2) if day in active else float("nan"),
                "静息心率": round(sum(rhr[day]) / len(rhr[day]), 1) if rhr.get(day) else float("nan"),
                "平均血氧": round(sum(s) / len(s), 1) if s else float("nan"),
                "最低血氧": round(min(s), 1) if s else float("nan"),
                "压力指数": round(sum(stress[day]) / len(stress[day]), 1) if stress.get(day) else float("nan"),
            }
        )
    return pd.DataFrame(rows).sort_values("日期").reset_index(drop=True)


def load_health_detail(export_dir: Path = config.EXPORT_DIR) -> pd.DataFrame:
    """优先读缓存（data/interim，几十 KB），缓存缺失时再从 200MB 的原始导出解析并写缓存。"""
    cache = config.HEALTH_DETAIL_CACHE
    if cache.exists():
        return pd.read_csv(cache, encoding="utf-8-sig", parse_dates=["日期"])
    df = parse_health_detail(export_dir)
    if not df.empty:
        cache.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(cache, index=False, encoding="utf-8-sig", lineterminator="\n")
        print(f"[info] 已生成健康明细缓存：{cache.name}（{len(df)} 天）")
    return df
