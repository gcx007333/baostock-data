-- =====================================================
-- 批量执行脚本：循环调用底背离核心存储过程 + 主信号存储过程
-- 用法：修改 @from_date 和 @to_date 后执行
-- =====================================================
USE BaoStockData;
GO

DECLARE @from_date DATE = '2026-03-01';   -- 起始日期
DECLARE @to_date   DATE = '2026-04-15';   -- 结束日期
DECLARE @current_date DATE = @from_date;
DECLARE @msg NVARCHAR(200);
DECLARE @error_count INT = 0;

WHILE @current_date <= @to_date
BEGIN
    SET @msg = CONCAT('正在处理日期: ', @current_date);
    RAISERROR(@msg, 0, 1) WITH NOWAIT;
    
    BEGIN TRY
        -- 第一步：执行底背离核心存储过程
        --EXEC usp_Divergence_Core_Update_V2 @analysis_date = @current_date;
        
        -- 第二步：执行主信号生成存储过程
        EXEC usp_QuantSignal_Main_V2 @analysis_date = @current_date;
    END TRY
    BEGIN CATCH
        SET @error_count = @error_count + 1;
        DECLARE @error_msg NVARCHAR(4000) = ERROR_MESSAGE();
        RAISERROR('错误: %s', 0, 1, @error_msg) WITH NOWAIT;
    END CATCH
    
    SET @current_date = DATEADD(DAY, 1, @current_date);
END

PRINT CONCAT('批量执行完成，共 ', DATEDIFF(DAY, @from_date, @to_date) + 1, ' 天，错误 ', @error_count, ' 次。');
GO