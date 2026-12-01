"""华为健康数据分析。

分层：
    parse   原始 JSON → 每日聚合（不做任何填补）
    dataset 多源合并 + 派生指标 + 数据质量标记
    analysis 统计推断（bootstrap 置信区间、等频分箱、控制变量回归）
    figures 用 Pillow 直接绘制图表（零额外依赖）
    report  生成 Markdown 分析报告
"""
