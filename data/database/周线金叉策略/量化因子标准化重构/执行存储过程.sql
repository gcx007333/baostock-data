-- =====================================================
-- 批量执行信号生成存储过程（指定日期范围）
-- 用法：修改 @from_date 和 @to_date 后执行
-- =====================================================
USE BaoStockData;
GO

DECLARE @from_date DATE = '2026-03-01';   -- 起始日期
DECLARE @to_date   DATE = '2026-03-01';   -- 结束日期
DECLARE @current_date DATE = @from_date;
DECLARE @msg NVARCHAR(200);

WHILE @current_date <= @to_date
BEGIN
    SET @msg = CONCAT('正在处理日期: ', @current_date);
    RAISERROR(@msg, 0, 1) WITH NOWAIT;
    
    BEGIN TRY
        EXEC usp_QuantSignal_Update_V1 
             @analysis_date = @current_date,
             @signal_filter = 'GOLDEN';   -- 可改为 'ALL' 或 'NEAR'
    END TRY
    BEGIN CATCH
        DECLARE @error_msg NVARCHAR(4000) = ERROR_MESSAGE();
        RAISERROR(@error_msg, 0, 1) WITH NOWAIT;
    END CATCH
    
    SET @current_date = DATEADD(DAY, 1, @current_date);
END

PRINT '批量执行完成。';
GO