-- ============================================================
-- 查询某只股票近期得分变化
-- ============================================================
SELECT [date],si.board_code,fd.stock_code, sb.code_name, total_score, rank, grade, 
       industry_score, core_score, fund_score, sentiment_score, trend_score,total_score, bonus_scaled
FROM factor_daily fd
LEFT JOIN stock_basic sb ON sb.code = stock_code and sb.type = '1'
LEFT JOIN stock_industry_sw si ON si.stock_code = fd.stock_code and si.board_level = '2' 
--WHERE stock_code in( 'sz.000933','sz.002230','sz.002773','sh.600160','sh.600879','sh.601881')
WHERE fd.stock_code in(
'sh.601107', --四川成渝
'sh.600025', --华能水电
'sz.300725', --药石科技
'sh.603099', --长白山
'sh.601225', --陕西煤业
'sz.301101', --明月镜片
'sh.600790', --轻纺城
'sh.600770', --综艺股份
'sh.688678', --福立旺
'sz.301608', --博实结
'sz.001326', --联域股份
'sh.688313', --仕佳光子
'sh.600686', --金龙汽车
'sz.002811', --郑中设计
'sz.300685', --艾德生物
'sz.301099', --雅创电子
'sz.002250', --联化科技
'sh.603638', --艾迪精密
'sh.601318', --中国平安
'sz.300805', --电声股份
'sh.601007', --金陵饭店
'sz.301150', --中一科技
'sh.600768', --富邦新材
'sh.603037', --凯众股份
'sh.688557', --兰剑智能
'sh.600128', --苏豪弘业
'sh.688113', --联测科技
'sh.605228', --神通科技
'sz.300787', --海能实业
'sz.002734', --利民股份
'sz.001335', --暂无匹配数据
'sz.002429', --暂无匹配数据
'sz.001326', --联域股份
'sh.601007', --金陵饭店
'sz.301150'  --中一科技
)
ORDER BY si.board_code,fd.stock_code,[date] DESC;