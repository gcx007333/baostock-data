USE [BaostockData];
GO

USE [BaostockData];
GO

-- ============================================
-- 1. 分组规则表 group_rules
-- ============================================
IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='group_rules' AND xtype='U')
BEGIN
    CREATE TABLE [dbo].[group_rules] (
        [rule_id]          INT IDENTITY(1,1) PRIMARY KEY,
        [group_name]       NVARCHAR(50) NOT NULL,
        [group_category]   NVARCHAR(20) NOT NULL,
        [sql_case_when]    NVARCHAR(2000) NOT NULL,
        [sort_order]       INT DEFAULT 0,
        [is_active]        BIT DEFAULT 1,
        [description]      NVARCHAR(500),
        [created_at]       DATETIME DEFAULT GETDATE(),
        [updated_at]       DATETIME DEFAULT GETDATE()
    );
END
GO

-- ============================================
-- 2. 策略配置表 strategies
-- ============================================
IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='strategies' AND xtype='U')
BEGIN
    CREATE TABLE [dbo].[strategies] (
        [strategy_id]      INT IDENTITY(1,1) PRIMARY KEY,
        [strategy_name]    NVARCHAR(50) NOT NULL,
        [strategy_key]     NVARCHAR(50) NOT NULL,
        [sql_template]     NVARCHAR(MAX) NOT NULL,
        [default_hold_days] INT DEFAULT 5,
        [is_active]        BIT DEFAULT 1,
        [description]      NVARCHAR(500),
        [created_at]       DATETIME DEFAULT GETDATE(),
        [updated_at]       DATETIME DEFAULT GETDATE()
    );
END
GO

-- ============================================
-- 3. 观察池表 watchlist
-- ============================================
IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='watchlist' AND xtype='U')
BEGIN
    CREATE TABLE [dbo].[watchlist] (
        [watch_id]         INT IDENTITY(1,1) PRIMARY KEY,
        [code]             NVARCHAR(20) NOT NULL,
        [code_name]        NVARCHAR(50),
        [strategy_key]     NVARCHAR(50),
        [add_date]         DATE NOT NULL DEFAULT CAST(GETDATE() AS DATE),
        [add_reason]       NVARCHAR(500),
        [target_price]     DECIMAL(10,3),
        [stop_price]       DECIMAL(10,3),
        [status]           NVARCHAR(20) DEFAULT '观察中',
        [close_date]       DATE,
        [close_reason]     NVARCHAR(200),
        [review_note]      NVARCHAR(500),
        [created_at]       DATETIME DEFAULT GETDATE(),
        [updated_at]       DATETIME DEFAULT GETDATE()
    );

    CREATE INDEX idx_watchlist_code ON [dbo].[watchlist]([code]);
    CREATE INDEX idx_watchlist_status ON [dbo].[watchlist]([status]);
    CREATE INDEX idx_watchlist_strategy ON [dbo].[watchlist]([strategy_key]);
END
GO

-- ============================================
-- 4. 提醒规则表 alert_rules
-- ============================================
IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='alert_rules' AND xtype='U')
BEGIN
    CREATE TABLE [dbo].[alert_rules] (
        [rule_id]          INT IDENTITY(1,1) PRIMARY KEY,
        [rule_name]        NVARCHAR(50) NOT NULL,
        [rule_type]        NVARCHAR(20) NOT NULL,
        [condition_json]   NVARCHAR(1000) NOT NULL,
        [is_active]        BIT DEFAULT 1,
        [description]      NVARCHAR(500),
        [created_at]       DATETIME DEFAULT GETDATE()
    );
END
GO

-- ============================================
-- 5. 观察池-提醒关联表 watchlist_alerts
-- ============================================
IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='watchlist_alerts' AND xtype='U')
BEGIN
    CREATE TABLE [dbo].[watchlist_alerts] (
        [id]               INT IDENTITY(1,1) PRIMARY KEY,
        [watch_id]         INT NOT NULL,
        [rule_id]          INT NOT NULL,
        [is_enabled]       BIT DEFAULT 1,
        [last_triggered]   DATETIME,
        [created_at]       DATETIME DEFAULT GETDATE(),
        FOREIGN KEY ([watch_id]) REFERENCES [dbo].[watchlist]([watch_id]) ON DELETE CASCADE,
        FOREIGN KEY ([rule_id]) REFERENCES [dbo].[alert_rules]([rule_id])
    );
END
GO

-- ============================================
-- 6. 提醒触发记录表 alert_logs
-- ============================================
IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='alert_logs' AND xtype='U')
BEGIN
    CREATE TABLE [dbo].[alert_logs] (
        [log_id]           INT IDENTITY(1,1) PRIMARY KEY,
        [watch_id]         INT NOT NULL,
        [rule_id]          INT,
        [code]             NVARCHAR(20) NOT NULL,
        [alert_time]       DATETIME DEFAULT GETDATE(),
        [alert_message]    NVARCHAR(500),
        [is_read]          BIT DEFAULT 0,
        [action_taken]     NVARCHAR(50),
        [note]             NVARCHAR(500),
        FOREIGN KEY ([watch_id]) REFERENCES [dbo].[watchlist]([watch_id])
    );
END
GO

-- ============================================
-- 7. 插入示例数据（分组规则）
-- ============================================
INSERT INTO [dbo].[group_rules] ([group_name], [group_category], [sql_case_when], [sort_order], [description])
SELECT '底背离质量等级', 'signal',
 'CASE 
    WHEN quality_grade = ''A'' THEN ''A级''
    WHEN quality_grade = ''B'' THEN ''B级''
    WHEN quality_grade = ''C'' THEN ''C级''
    ELSE ''未评级''
  END',
 1, '底背离信号的质量等级'
WHERE NOT EXISTS (SELECT 1 FROM [dbo].[group_rules] WHERE group_name = '底背离质量等级');

INSERT INTO [dbo].[group_rules] ([group_name], [group_category], [sql_case_when], [sort_order], [description])
SELECT '大盘MACD状态', 'market',
 'CASE 
    WHEN market_dif > market_dea THEN ''金叉区域''
    ELSE ''死叉区域''
  END',
 2, '大盘（sh.000001）MACD状态'
WHERE NOT EXISTS (SELECT 1 FROM [dbo].[group_rules] WHERE group_name = '大盘MACD状态');

-- ============================================
-- 8. 插入示例数据（提醒规则）
-- ============================================
INSERT INTO [dbo].[alert_rules] ([rule_name], [rule_type], [condition_json], [description])
SELECT '价格突破5日高点', 'price', '{"field":"close","op":">=","source":"high_5d"}', '收盘价 >= 最近5日最高价'
WHERE NOT EXISTS (SELECT 1 FROM [dbo].[alert_rules] WHERE rule_name = '价格突破5日高点');

INSERT INTO [dbo].[alert_rules] ([rule_name], [rule_type], [condition_json], [description])
SELECT '观察满7天', 'time', '{"field":"days","op":">=","value":7}', '加入观察池满7天提醒'
WHERE NOT EXISTS (SELECT 1 FROM [dbo].[alert_rules] WHERE rule_name = '观察满7天');

INSERT INTO [dbo].[alert_rules] ([rule_name], [rule_type], [condition_json], [description])
SELECT 'MACD金叉', 'indicator', '{"field":"macd","op":"cross_above","value":0}', 'MACD金叉提醒'
WHERE NOT EXISTS (SELECT 1 FROM [dbo].[alert_rules] WHERE rule_name = 'MACD金叉');

PRINT '数据库表创建完成！';