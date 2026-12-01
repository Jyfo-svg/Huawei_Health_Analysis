"""项目级配置：路径、常量、字段定义。

设计原则
--------
1. 所有路径都从仓库根目录推导，克隆到任何机器、任何盘符都能直接跑；
2. 需要"项目外"资源的目录（华为隐私中心导出的大体积 JSON）通过环境变量注入，
   并配合 data/interim/ 下的缓存，保证没有原始导出时仍可复现分析结果。
"""

from __future__ import annotations

import os
from datetime import timedelta, timezone
from pathlib import Path

# --------------------------------------------------------------------------
# 路径
# --------------------------------------------------------------------------
# 仓库根目录 = 本文件所在目录(src/)的上一级
ROOT: Path = Path(os.environ.get("HH_ROOT", Path(__file__).resolve().parents[1]))

DATA_DIR: Path = ROOT / "data"
# 原始数据目录可用环境变量覆盖，便于把仓库与 160MB 的原始导出分开存放
RAW_DIR: Path = Path(os.environ.get("HH_RAW_DIR", DATA_DIR / "raw"))
INTERIM_DIR: Path = DATA_DIR / "interim"
PROCESSED_DIR: Path = DATA_DIR / "processed"
REPORTS_DIR: Path = ROOT / "reports"
IMAGES_DIR: Path = ROOT / "images"

RAW_SLEEP: Path = RAW_DIR / "sleep_health_detail.json"
RAW_HEART: Path = RAW_DIR / "heart_health_detail.json"
RAW_SPORT: Path = RAW_DIR / "sport_health_detail.json"

# 华为隐私中心导出的 "Health detail data & description" 目录（约 200MB，含卡路里/静息心率/血氧/压力）。
# 该目录不随仓库分发；首次使用时指向自己的导出目录即可，之后走缓存。
EXPORT_DIR: Path = Path(
    os.environ.get(
        "HUAWEI_EXPORT_DIR",
        r"D:\DA\sporthealth\HUAWEI_HEALTH_20260324102057\Health detail data & description",
    )
)
# 从上面的大目录里抽出的"每日一行"小表，约 30KB，可入库，用来替代 200MB 原始文件
HEALTH_DETAIL_CACHE: Path = INTERIM_DIR / "health_detail_daily.csv"

MERGED_CSV: Path = PROCESSED_DIR / "health_daily_summary.csv"
CLEANED_CSV: Path = PROCESSED_DIR / "health_daily_summary_cleaned.csv"

# --------------------------------------------------------------------------
# 常量
# --------------------------------------------------------------------------
TZ = timezone(timedelta(hours=8))  # 华为数据 timeZone=+0800
DATE_FMT = "%Y-%m-%d"

WEEKDAYS = {0: "周一", 1: "周二", 2: "周三", 3: "周四", 4: "周五", 5: "周六", 6: "周日"}
WEEKEND = {"周六", "周日"}

# 夜间睡眠的四种分期
NIGHT_KEYS = {
    "PROFESSIONAL_SLEEP_DREAM": "快速眼动时长",
    "PROFESSIONAL_SLEEP_SHALLOW": "浅睡时长",
    "PROFESSIONAL_SLEEP_DEEP": "深睡时长",
    "PROFESSIONAL_SLEEP_WAKE": "清醒时长",
}
NOON_KEY = "PROFESSIONAL_SLEEP_NOON"

# 输出列顺序：前 23 列与原版保持一致，保证既有的 SQL / Tableau 连接不中断；
# 之后追加的是派生列与数据质量标记列。
BASE_COLS = [
    "日期", "REM时长", "午睡时长", "浅睡时长", "深睡时长", "清醒时长",
    "夜间总睡眠", "在床时间", "睡眠效率", "深睡比例", "浅睡比例", "快速眼动比例",
    "是否午睡", "星期", "总步数", "总时长", "基础代谢", "活动消耗", "全天总消耗",
    "平均心率", "最小心率", "最大心率", "记录条数",
]

EXTRA_COLS = [
    "入睡时间", "起床时间", "睡眠中点", "入睡偏移", "睡眠中点偏移", "睡眠片段数",
    "静息心率", "最低血氧", "平均血氧", "压力指数",
    "有睡眠数据", "有运动数据", "有卡路里数据", "有心率数据", "健康详情数据",
    "睡眠记录有效",
]

# 睡眠分期参考区间（成人，AASM 手册 / 中国睡眠研究会科普口径），仅用于对照，不作为诊断标准
STAGE_REFERENCE = {
    "深睡比例": (13.0, 23.0),
    "快速眼动比例": (20.0, 25.0),
    "浅睡比例": (45.0, 60.0),
}

# bootstrap 重抽样次数：2000 次在 300 行样本上足够稳定，单次全流程 < 1s
N_BOOT = 2000
RANDOM_SEED = 20240501

# 导出于当天白天进行，当天尚未结束：运动/代谢/生理指标为不完整值，
# 仅保留其睡眠记录，其余日间指标置为缺失（而不是当作真实的"低活动日"）。
PARTIAL_DATES = ["2026-03-24"]

# 华为对"未识别到有效区间"的内置哨兵值，出现在睡眠分段的起止时间上
TIME_SENTINEL = "23:59"


def ensure_dirs() -> None:
    """创建所有输出目录（幂等）。"""
    for d in (INTERIM_DIR, PROCESSED_DIR, REPORTS_DIR, IMAGES_DIR):
        d.mkdir(parents=True, exist_ok=True)
