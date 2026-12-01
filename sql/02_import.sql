-- ============================================================
-- 02_import.sql
-- 导入 data/processed/health_daily_summary_cleaned.csv
--
-- 前置条件：
--   1) my.cnf / my.ini 中设置 local_infile=1，或在会话中执行下面两行
--   2) CSV 由 pandas 以 encoding='utf-8-sig'、lineterminator='\n' 写出
--      ——注意是 LF，不是 CRLF，因此 LINES TERMINATED BY '\n'
--   3) 请把下面的路径改成你本机的绝对路径（MySQL 的 LOAD DATA 需要绝对路径）
-- ============================================================

SET GLOBAL local_infile = 1;

LOAD DATA LOCAL INFILE 'D:/DA/Huawei_Health_Analysis/data/processed/health_daily_summary_cleaned.csv'
INTO TABLE health_daily_summary_cleaned
CHARACTER SET utf8mb4
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 LINES                       -- 跳过表头（含 UTF-8 BOM）
(
  日期, REM时长, 午睡时长, 浅睡时长, 深睡时长, 清醒时长,
  夜间总睡眠, 在床时间, 睡眠效率, 深睡比例, 浅睡比例, 快速眼动比例,
  是否午睡, 星期, 总步数, 总时长, 基础代谢, 活动消耗, 全天总消耗,
  平均心率, 最小心率, 最大心率, 记录条数,
  入睡时间, 起床时间, 睡眠中点, 入睡偏移, 睡眠中点偏移, 睡眠片段数,
  静息心率, 最低血氧, 平均血氧, 压力指数,
  有睡眠数据, 有运动数据, 有卡路里数据, 有心率数据, 健康详情数据, 睡眠记录有效
);

-- 空字段导入后的自检：数值列应为 NULL 而不是 0
SELECT
  COUNT(*)                                        AS 总行数,
  SUM(夜间总睡眠 IS NULL)                          AS 睡眠缺失行数,
  SUM(有睡眠数据 = 1)                              AS 有睡眠数据行数,
  SUM(睡眠记录有效 = 1)                            AS 有效夜间数,
  MIN(日期)                                        AS 起始日,
  MAX(日期)                                        AS 结束日
FROM health_daily_summary_cleaned;
