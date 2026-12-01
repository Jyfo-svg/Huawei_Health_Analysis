-- ============================================================
-- 04_data_quality.sql
-- 数据质量体检：导出后先跑这一组，确认"缺失是缺失、不是被填成 0"
-- ============================================================

-- 1) 行数、日期范围、是否有重复日期
SELECT
    COUNT(*)                          AS 总行数,
    COUNT(DISTINCT 日期)              AS 不同日期数,
    MIN(日期)                         AS 起始日,
    MAX(日期)                         AS 结束日,
    DATEDIFF(MAX(日期), MIN(日期)) + 1 AS 日历天数
FROM health_daily_summary_cleaned;

-- 2) 各数据源覆盖率（缺失必须表现为 NULL）
SELECT '睡眠' AS 数据源, COUNT(夜间总睡眠) AS 有记录天数 FROM health_daily_summary_cleaned
UNION ALL SELECT '有效夜间', COUNT(*) FROM health_daily_summary_cleaned WHERE 睡眠记录有效 = 1
UNION ALL SELECT '步数',     COUNT(总步数)   FROM health_daily_summary_cleaned
UNION ALL SELECT '活动消耗', COUNT(活动消耗) FROM health_daily_summary_cleaned
UNION ALL SELECT '静息心率', COUNT(静息心率) FROM health_daily_summary_cleaned
UNION ALL SELECT '血氧',     COUNT(平均血氧) FROM health_daily_summary_cleaned
UNION ALL SELECT '压力',     COUNT(压力指数) FROM health_daily_summary_cleaned;

-- 3) 内部一致性：睡眠效率 = (在床时间-清醒时长)/在床时间
SELECT
    COUNT(*) AS 不一致行数
FROM health_daily_summary_cleaned
WHERE 在床时间 > 0
  AND ABS(睡眠效率 - (在床时间 - 清醒时长) / 在床时间 * 100) > 0.5;

-- 4) 被标记为无效的夜间，看看到底是什么问题
SELECT 日期, 入睡时间, 起床时间, 在床时间, 夜间总睡眠, 睡眠效率
FROM health_daily_summary_cleaned
WHERE 有睡眠数据 = 1 AND 睡眠记录有效 = 0
ORDER BY 日期;

-- 5) 按月覆盖率，用来判断某段时间是否整体缺测
SELECT
    DATE_FORMAT(日期, '%Y-%m')                    AS 月份,
    COUNT(*)                                      AS 天数,
    SUM(睡眠记录有效 = 1)                          AS 有效夜间,
    ROUND(AVG(夜间总睡眠), 2)                      AS 平均睡眠时长,
    ROUND(AVG(深睡比例), 2)                        AS 平均深睡比例
FROM health_daily_summary_cleaned
GROUP BY 月份
ORDER BY 月份;
