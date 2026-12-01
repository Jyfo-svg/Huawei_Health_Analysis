-- ============================================================
-- 01_create_table.sql
-- 与 data/processed/health_daily_summary_cleaned.csv 的列一一对应
-- MySQL 8.0+；字符集统一 utf8mb4，避免中文列名/星期值乱码
-- ============================================================

DROP TABLE IF EXISTS health_daily_summary_cleaned;

CREATE TABLE health_daily_summary_cleaned (
    -- ---- 主键 ----
    日期              DATE          NOT NULL COMMENT '记录日；夜间睡眠按起床日归属',

    -- ---- 睡眠分期（分钟）----
    REM时长           DECIMAL(6,1)  NULL COMMENT '快速眼动睡眠时长',
    午睡时长          DECIMAL(6,1)  NULL COMMENT '午睡累计时长；0 表示当天没有午睡',
    浅睡时长          DECIMAL(6,1)  NULL,
    深睡时长          DECIMAL(6,1)  NULL,
    清醒时长          DECIMAL(6,1)  NULL COMMENT '夜间睡眠窗口内的清醒累计',

    -- ---- 睡眠衍生指标 ----
    夜间总睡眠        DECIMAL(4,2)  NULL COMMENT '小时；(REM+浅睡+深睡)/60',
    在床时间          DECIMAL(6,1)  NULL COMMENT '分钟；首段入睡到末段起床，不含入睡潜伏期',
    睡眠效率          DECIMAL(5,2)  NULL COMMENT '%；(在床时间-清醒时长)/在床时间',
    深睡比例          DECIMAL(5,2)  NULL COMMENT '%',
    浅睡比例          DECIMAL(5,2)  NULL COMMENT '%',
    快速眼动比例      DECIMAL(5,2)  NULL COMMENT '%',
    是否午睡          TINYINT(1)    NULL COMMENT '1=有午睡，0=无，NULL=当天无睡眠数据',
    星期              VARCHAR(2)    NULL,

    -- ---- 活动与代谢 ----
    总步数            INT           NULL,
    总时长            DECIMAL(6,1)  NULL COMMENT '运动时长（分钟）',
    基础代谢          DECIMAL(7,1)  NULL COMMENT 'kcal；导出中仅部分日期存在',
    活动消耗          DECIMAL(8,2)  NULL COMMENT 'kcal；当日累计值',
    全天总消耗        DECIMAL(8,1)  NULL COMMENT '派生列=基础代谢+活动消耗，不参与统计分析',
    平均心率          DECIMAL(5,2)  NULL,
    最小心率          INT           NULL,
    最大心率          INT           NULL,
    记录条数          INT           NULL COMMENT '当日动态心率采样点数量，可视为佩戴时长代理',

    -- ---- 时间点与生理指标 ----
    入睡时间          CHAR(5)       NULL COMMENT 'HH:MM',
    起床时间          CHAR(5)       NULL COMMENT 'HH:MM',
    睡眠中点          CHAR(5)       NULL COMMENT 'HH:MM',
    入睡偏移          DECIMAL(4,2)  NULL COMMENT '距 18:00 的小时数，用于求均值/标准差',
    睡眠中点偏移      DECIMAL(4,2)  NULL COMMENT '距 18:00 的小时数',
    睡眠片段数        INT           NULL,
    静息心率          DECIMAL(4,1)  NULL,
    最低血氧          DECIMAL(4,1)  NULL,
    平均血氧          DECIMAL(4,1)  NULL,
    压力指数          DECIMAL(4,1)  NULL,

    -- ---- 数据质量标记（1=有该来源的真实记录）----
    有睡眠数据        TINYINT(1)    NULL,
    有运动数据        TINYINT(1)    NULL,
    有卡路里数据      TINYINT(1)    NULL,
    有心率数据        TINYINT(1)    NULL,
    健康详情数据      TINYINT(1)    NULL,
    睡眠记录有效      TINYINT(1)    NULL COMMENT '1=可用于统计分析的有效夜间',

    PRIMARY KEY (日期),
    KEY idx_weekday (星期),
    KEY idx_valid (睡眠记录有效)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '华为健康数据日粒度宽表（缺失保留 NULL，不做填充）';
