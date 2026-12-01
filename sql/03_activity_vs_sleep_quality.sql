-- ============================================================
-- 03_activity_vs_sleep_quality.sql
-- 日间活动量 → 当晚睡眠质量
--
-- 与旧版的两个关键修复：
--   1) 旧版 CASE WHEN 用 `> 500 AND < 1000`，正好等于 500/1000/1500/2000 的行
--      会落到 NULL 并被 WHERE 静默丢弃；这里统一成左闭右开区间。
--   2) 旧版 lead(...) OVER() 没有 ORDER BY，窗口顺序不确定，
--      "次晚"可能取到任意一天；这里显式 ORDER BY 日期。
-- ============================================================

-- ---------- 方案 A：等频五分位（推荐，样本量均衡）----------
WITH paired AS (
    SELECT
        日期,
        活动消耗,
        记录条数,
        星期,
        LEAD(深睡比例) OVER (ORDER BY 日期) AS 次晚深睡比例,
        LEAD(睡眠效率) OVER (ORDER BY 日期) AS 次晚睡眠效率,
        LEAD(清醒时长) OVER (ORDER BY 日期) AS 次晚清醒时长
    FROM health_daily_summary_cleaned
    WHERE 睡眠记录有效 = 1            -- 只在有效夜间上做配对，避免异常窗口
),
binned AS (
    SELECT
        paired.*,
        NTILE(5) OVER (ORDER BY 活动消耗) AS 活动五分位
    FROM paired
    WHERE 次晚深睡比例 IS NOT NULL
)
SELECT
    活动五分位,
    COUNT(*)                          AS 天数,
    CONCAT(ROUND(MIN(活动消耗)), '–', ROUND(MAX(活动消耗))) AS 活动消耗区间,
    ROUND(AVG(次晚深睡比例), 2)        AS 平均深睡比例,
    ROUND(AVG(次晚睡眠效率), 2)        AS 平均睡眠效率,
    ROUND(AVG(次晚清醒时长), 1)        AS 平均清醒时长,
    ROUND(STDDEV_SAMP(次晚深睡比例), 2) AS 深睡比例标准差
FROM binned
GROUP BY 活动五分位
ORDER BY 活动五分位;

-- ---------- 方案 B：固定区间（保留旧版视角，用于说明为什么不能这样分）----------
WITH act_part AS (
    SELECT
        CASE
            WHEN 活动消耗 <  500              THEN '0–500'
            WHEN 活动消耗 < 1000              THEN '500–1000'
            WHEN 活动消耗 < 1500              THEN '1000–1500'
            WHEN 活动消耗 < 2000              THEN '1500–2000'
            WHEN 活动消耗 < 3000              THEN '2000–3000'
            ELSE                                   '3000+'
        END AS 消耗分段,
        活动消耗,
        LEAD(睡眠效率) OVER (ORDER BY 日期) AS 次晚睡眠效率,
        LEAD(深睡比例) OVER (ORDER BY 日期) AS 次晚深睡比例,
        LEAD(清醒时长) OVER (ORDER BY 日期) AS 次晚清醒时长
    FROM health_daily_summary_cleaned
    WHERE 睡眠记录有效 = 1
)
SELECT
    消耗分段,
    COUNT(*)                   AS 天数,      -- 末端分段样本量会暴露可信度
    ROUND(AVG(次晚睡眠效率), 2) AS 平均睡眠效率,
    ROUND(AVG(次晚深睡比例), 2) AS 平均深睡比例,
    ROUND(AVG(次晚清醒时长), 1) AS 平均清醒时长
FROM act_part
WHERE 次晚睡眠效率 IS NOT NULL
GROUP BY 消耗分段
ORDER BY MIN(活动消耗);

-- ---------- 补充：控制佩戴时长的分组对照 ----------
-- 记录条数（心率采样点数）可视为佩戴时长代理，与睡眠时长相关约 -0.4，
-- 是典型测量偏差，必须与活动量一起看。
SELECT
    CASE WHEN 记录条数 < 500 THEN '<500'
         WHEN 记录条数 < 650 THEN '500–650'
         ELSE '≥650' END       AS 佩戴时长分组,
    COUNT(*)                   AS 天数,
    ROUND(AVG(夜间总睡眠), 2)   AS 平均睡眠时长,
    ROUND(AVG(睡眠效率), 2)     AS 平均睡眠效率,
    ROUND(AVG(活动消耗), 1)     AS 平均活动消耗
FROM health_daily_summary_cleaned
WHERE 睡眠记录有效 = 1
GROUP BY 佩戴时长分组
ORDER BY MIN(记录条数);
