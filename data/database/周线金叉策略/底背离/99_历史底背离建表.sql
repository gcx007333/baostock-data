-- 删除旧表（如需保留数据，请先备份）
DROP TABLE IF EXISTS dbo.divergence_signal_history_v2;

CREATE TABLE dbo.divergence_signal_history_v2 (
    id INT IDENTITY(1,1) PRIMARY KEY,
    code VARCHAR(20) NOT NULL,
    phase VARCHAR(20) NOT NULL,               -- '等待金叉' / '即将金叉' / '已金叉'
    first_detected_date DATE,                 -- 首次进入该阶段的日期
    first_score INT,                          -- 进入该阶段时的评分
    latest_score INT,                         -- 最新评分
    score_trend VARCHAR(10),                  -- '上升' / '下降' / '平稳'
    update_date DATE,                         -- 最后更新日期
    golden_date DATE NULL,                    -- 金叉日期（仅当 phase='已金叉' 时有值）
    is_active TINYINT DEFAULT 1,              -- 当前是否仍处于该阶段
    CONSTRAINT UQ_div_code_phase_active UNIQUE (code, phase, is_active)
);

-- 索引优化
CREATE INDEX IX_history_code ON dbo.divergence_signal_history_v2(code);
CREATE INDEX IX_history_active ON dbo.divergence_signal_history_v2(is_active, phase);