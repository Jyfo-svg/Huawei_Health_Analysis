"""一键复现全流程。

用法
----
    python run_pipeline.py              # 全流程：清洗 → 分析 → 图表 → 报告
    python run_pipeline.py --skip-fig   # 跳过绘图（无 Pillow 环境时）
    python run_pipeline.py --from-csv   # 跳过原始 JSON 解析，直接用已有的清洗结果

产物
----
    data/processed/health_daily_summary.csv           未清洗宽表
    data/processed/health_daily_summary_cleaned.csv   分析用宽表（缺失保留 NaN）
    reports/*.csv                                     各张分析表
    reports/FINDINGS.md                               分析报告
    images/                                           图表
"""

from __future__ import annotations

import argparse
import sys

import pandas as pd

from src import analysis, config, dataset


TABLE_FILES = {
    "coverage": "00_coverage.csv",
    "kpi": "01_kpi_summary.csv",
    "nap": "02_nap_effect.csv",
    "activity_quintile": "03_activity_quintile.csv",
    "activity_fixed": "03b_activity_fixed_bins.csv",
    "weekday": "04_weekday.csv",
    "corr": "05_correlation.csv",
    "lag": "06_lag_crosscorrelation.csv",
    "regularity": "07_regularity.csv",
    "stage": "08_stage_reference.csv",
    "bedtime": "09_bedtime_groups.csv",
}


def load_or_build(from_csv: bool = False) -> pd.DataFrame:
    if from_csv:
        if not config.CLEANED_CSV.exists():
            sys.exit(f"找不到 {config.CLEANED_CSV}，请先运行不带 --from-csv 的完整流程")
        print(f"[i] 直接读取 {config.CLEANED_CSV.name}")
        df = pd.read_csv(config.CLEANED_CSV, encoding="utf-8-sig", parse_dates=["日期"])
    else:
        df = dataset.build_cleaned()
        dataset.write_csvs(df)
    return df


def main() -> None:
    ap = argparse.ArgumentParser(description="华为健康数据分析 - 全流程")
    ap.add_argument("--skip-fig", action="store_true", help="跳过图表生成")
    ap.add_argument("--from-csv", action="store_true", help="直接使用已有清洗结果")
    args = ap.parse_args()

    config.ensure_dirs()
    df = load_or_build(args.from_csv)

    print("\n[analysis] 计算指标、置信区间与回归 …")
    df = dataset.normalize_flags(df)
    res = analysis.run_all(df)

    print("\n[reports] 写出分析表 …")
    for key, name in TABLE_FILES.items():
        table = res["tables"].get(key)
        if table is None or table.empty:
            continue
        path = config.REPORTS_DIR / name
        table.to_csv(path, index=False, encoding="utf-8-sig", lineterminator="\n")
        print(f"      {name}")

    if not args.skip_fig:
        from src import figures

        print("\n[figures] 绘制图表 …")
        figures.make_all(df, res)

    from src import report

    print("\n[report] 生成 FINDINGS.md …")
    md = report.build(df, res)
    (config.REPORTS_DIR / "FINDINGS.md").write_text(md, encoding="utf-8")
    print(f"      reports/FINDINGS.md（{len(md)} 字符）")

    print("\n[done] 全流程完成。")


if __name__ == "__main__":
    main()
