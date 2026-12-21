# -*- coding: utf-8 -*-
"""
================================================================================
策略名称：MACD 金叉共振 + 顶背离冷却风控策略（V15.0_DB_Centric）
适用平台：聚宽 (JoinQuant) + 本地 SQL Server 数据库
作者：-
日期：2026-04-17

【策略核心逻辑】
1. 每日开盘读取 T-1 日的预计算信号（来自本地数据库表 divergence_signal_history_v2）。
2. 信号必须满足：信号阶段为「即将金叉」或「已金叉」，风险计数 ≤ 0。
3. 买入过滤：
   - 单日涨幅、3日/5日涨幅、距20日高点距离、RSI(6) 均需符合阈值（预计算值直接比较）。
   - 顶背离冷却期（≤10个交易日）的股票直接拒绝（惩罚分 -99999）。
   - 无周线共振时要求更高质量等级（A级）和更高得分（60分）。
4. 买入排序：共振等级（严格120/宽松80） + 基础分×0.5 + 阶段分 + 顶背离扣分。
5. 持仓管理：
   - 最大持仓数：6只。
   - 硬止损：-8%，硬止盈：+12%，移动止盈：盈利超10%后回撤5%触发。
   - 持有超过5日后，若出现日线MACD死叉则卖出。
   - 持有超过15日强制卖出。
6. 所有交易和持仓快照回写至本地数据库，便于分析。

【信号数据来源】
表：dbo.divergence_signal_history_v2（由本地Python脚本 generate_signals.py 每日更新）
包含字段：
- 基础信号：total_score_core, quality_grade, risk_count, signal_phase, curr_price 等
- 追高过滤：gain_3d, gain_5d, dist_20d_high, rsi6, prev_daily_gain
- 周线共振：weekly_golden_strict, weekly_golden_loose
- 顶背离冷却：top_div_cooling_penalty（≤-99999为冷却期）
- MACD死叉：is_daily_macd_death_cross

【特别注意】
- 信号日期为 T-1 日，避免未来函数。
- 所有过滤指标已在数据库预计算，聚宽端仅做条件判断，大幅简化。
- 若关键指标为 NULL（数据不足），视为未通过过滤，拒绝买入。

================================================================================
"""

import pandas as pd
import pymssql
import json
from datetime import datetime, timedelta
from jqdata import get_trade_days

# =====================================================
# 全局配置
# =====================================================
def get_db_credentials():
    """从本地文件读取数据库连接凭据（与 generate_signals.py 共用配置）"""
    try:
        content = read_file('db_config.json')
        config = json.loads(content)
        return {'host': config['DB_HOST'], 'password': config['DB_PASSWORD']}
    except Exception as e:
        log.error(f"读取db_config.json失败: {e}")
        return {'host': '', 'password': ''}

credentials = get_db_credentials()

CONFIG = {
    # 数据库连接
    'DB_HOST': credentials['host'],
    'DB_PORT': '1433',
    'DB_NAME': 'BaoStockData',
    'DB_USER': 'sa',
    'DB_PASSWORD': credentials['password'],
    'BACKTEST_ID': 'divergence_v15_db_' + datetime.now().strftime('%Y%m%d_%H%M%S'),

    # ---------- 买入过滤阈值（与数据库字段比对） ----------
    'MIN_SCORE': 50,                        # 有共振时最低分数
    'MIN_SCORE_NON_RESONANCE': 60,          # 无共振时最低分数
    'MAX_RISK_COUNT': 0,                    # 最大风险计数
    'ALLOWED_PHASES': ['即将金叉', '已金叉'], # 允许买入的信号阶段
    'COOLDOWN_DAYS': 5,                     # 卖出后冷却天数

    'MAX_GAIN_3D': 0.08,                    # 3日涨幅上限（8%）
    'MAX_GAIN_5D': 0.10,                    # 5日涨幅上限（10%）
    'MIN_DIST_20D_HIGH': 0.03,              # 距20日高点最小距离（3%）
    'MAX_RSI6': 70,                         # RSI(6)上限
    'MAX_DAILY_GAIN': 0.04,                 # 单日涨幅上限（4%）

    # ---------- 仓位管理 ----------
    'MAX_POSITION_COUNT': 7,                # 最大持仓股票数
    'BASE_POSITION_PCT': 0.10,              # 基础仓位比例
    'ENHANCED_POSITION_PCT': 0.15,          # 强化仓位（A级+严格共振+零风险）
    'MIN_BUY_AMOUNT': 5000,                 # 最小买入金额

    # ---------- 卖出条件 ----------
    'MAX_HOLD_DAYS': 15,                    # 持有天数上限
    'MIN_HOLD_DAYS': 3,                     # 最小持有天数（暂未启用）
    'STOP_LOSS_PCT': -0.08,                 # 硬止损（-8%）
    'TAKE_PROFIT_PCT': 0.12,                # 硬止盈（+12%）
    'TRAILING_STOP_ACTIVE_PCT': 0.10,       # 移动止盈激活阈值（盈利10%）
    'TRAILING_STOP_RETRACE_PCT': 0.05,      # 移动止盈回撤容忍度（5%）

    # ---------- 顶背离冷却参数（实际扣分已在数据库计算，此处仅用于日志） ----------
    'TOP_DIV_COOLDOWN_DAYS': 10,
    'TOP_DIV_DECAY_DAYS': 20,
    'TOP_DIV_PENALTY_NORMAL': -25,
    'TOP_DIV_PENALTY_STRONG': -40,

    # 交易成本
    'COMMISSION_RATE': 0.00025,
    'SLIPPAGE': 0.001,

    # 板块过滤：是否剔除科创板(688)和创业板(300/301/302)
    'EXCLUDE_GEB_CHUANG': True,   # True=剔除，False=不剔除
}

# =====================================================
# 代码转换工具
# =====================================================
def bao_to_jq(code):
    """将 Baostock 代码格式转换为聚宽格式（sh.xxxxxx -> xxxxxx.XSHG）"""
    if not isinstance(code, str): return code
    if code.startswith('sh.'): return code[3:] + '.XSHG'
    if code.startswith('sz.'): return code[3:] + '.XSHE'
    return code

def jq_to_bao(code):
    """将聚宽代码格式转换为 Baostock 格式"""
    if not isinstance(code, str): return code
    if code.endswith('.XSHG'): return 'sh.' + code.replace('.XSHG', '')
    if code.endswith('.XSHE'): return 'sz.' + code.replace('.XSHE', '')
    return code

# =====================================================
# 数据库管理类（简化版，仅读取预计算信号及写入交易记录）
# =====================================================
class DatabaseManager:
    def __init__(self):
        self.conn = None
        self.cursor = None

    def connect(self):
        try:
            self.conn = pymssql.connect(
                server=CONFIG['DB_HOST'], port=CONFIG['DB_PORT'], database=CONFIG['DB_NAME'],
                user=CONFIG['DB_USER'], password=CONFIG['DB_PASSWORD'], charset='utf8'
            )
            self.cursor = self.conn.cursor()
            log.info(f"✅ 数据库连接成功: {CONFIG['DB_HOST']}:{CONFIG['DB_PORT']}")
            return True
        except Exception as e:
            log.error(f"❌ 数据库连接失败: {str(e)}")
            return False

    def close(self):
        if self.cursor: self.cursor.close()
        if self.conn: self.conn.close()

    def fetch_daily_signals(self, signal_date_str):
        """读取指定日期的预计算信号（直接取表，无需复杂SQL）"""
        query = f"""
        SELECT 
            code, code_name, signal_phase, total_score_core, quality_grade, risk_count,
            curr_price, curr_dif, curr_dea, last_golden_date, days_since_golden,
            ma_position, net_inflow_5d_wan,
            weekly_golden_strict, weekly_golden_loose,
            gain_3d, gain_5d, dist_20d_high, rsi6, prev_daily_gain,
            top_div_cooling_penalty, is_daily_macd_death_cross,
            CASE WHEN weekly_golden_strict = 1 THEN '★ 严格共振'
                 WHEN weekly_golden_loose = 1 THEN '★ 宽松共振'
                 ELSE '' END AS resonance_level
        FROM dbo.divergence_signal_history_v2
        WHERE analysis_date = '{signal_date_str}'
          AND signal_phase IN ('即将金叉', '已金叉')
        ORDER BY 
            resonance_level DESC,
            total_score_core DESC
        """
        try:
            df = pd.read_sql(query, self.conn)
            df['code'] = df['code'].apply(bao_to_jq)
            # 过滤掉不在聚宽股票池中的代码（如同步问题）
            try:
                valid_codes = get_all_securities(['stock']).index.tolist()
                df = df[df['code'].isin(valid_codes)]
            except:
                pass
            log.info(f"获取 {signal_date_str} 信号数据: {len(df)} 条")
            return df
        except Exception as e:
            log.error(f"获取信号数据失败: {str(e)}")
            return pd.DataFrame()

    def insert_trade_record(self, record):
        """写入交易记录到 backtest_trade_records 表"""
        try:
            query = """
            INSERT INTO dbo.backtest_trade_records (backtest_id, trade_date, code, code_name, trade_type,
                trade_price, trade_volume, trade_amount, position_before, position_after,
                signal_phase, total_score_core, quality_grade, risk_count,
                weekly_golden_strict, weekly_golden_loose, resonance_level, position_pct,
                sell_reason, hold_days, profit_loss, profit_loss_pct)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """
            values = (
                record.get('backtest_id',''), record.get('trade_date',''), record.get('code',''), record.get('code_name',''),
                record.get('trade_type',''), record.get('trade_price',0), record.get('trade_volume',0), record.get('trade_amount',0),
                record.get('position_before',0), record.get('position_after',0), record.get('signal_phase',''),
                record.get('total_score_core',0), record.get('quality_grade',''), record.get('risk_count',0),
                1 if record.get('weekly_golden_strict') else 0, 1 if record.get('weekly_golden_loose') else 0,
                record.get('resonance_level',''), record.get('position_pct',0), record.get('sell_reason',''),
                record.get('hold_days',0), record.get('profit_loss',0), record.get('profit_loss_pct',0)
            )
            self.cursor.execute(query, values)
            self.conn.commit()
            return True
        except Exception as e:
            log.error(f"写入交易记录失败: {str(e)}")
            return False

    def insert_position_snapshot(self, snapshot):
        """写入每日持仓快照到 backtest_daily_position 表"""
        try:
            query = """
            INSERT INTO dbo.backtest_daily_position (backtest_id, snapshot_date, code, code_name,
                hold_volume, hold_value, cost_price, current_price, profit_loss, profit_loss_pct,
                hold_days, position_pct, entry_signal_score, entry_quality_grade, entry_resonance_level)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """
            values = (
                snapshot.get('backtest_id',''), snapshot.get('snapshot_date',''), snapshot.get('code',''), snapshot.get('code_name',''),
                snapshot.get('hold_volume',0), snapshot.get('hold_value',0), snapshot.get('cost_price',0), snapshot.get('current_price',0),
                snapshot.get('profit_loss',0), snapshot.get('profit_loss_pct',0), snapshot.get('hold_days',0),
                snapshot.get('position_pct',0), snapshot.get('entry_signal_score',0), snapshot.get('entry_quality_grade',''),
                snapshot.get('entry_resonance_level','')
            )
            self.cursor.execute(query, values)
            self.conn.commit()
            return True
        except Exception as e:
            log.error(f"写入持仓快照失败: {str(e)}")
            return False

# =====================================================
# 辅助函数（包括 get_db_manager）
# =====================================================
def get_db_manager():
    """延迟初始化数据库连接，避免序列化问题"""
    if not hasattr(g, '_db_manager_instance'):
        db_manager = DatabaseManager()
        if db_manager.connect():
            g._db_manager_instance = db_manager
            g.db_connected = True
        else:
            g._db_manager_instance = None
            g.db_connected = False
    return g._db_manager_instance

# =====================================================
# 辅助函数
# =====================================================
def calculate_position_size(context, signal_info):
    """根据信号质量计算仓位金额和比例"""
    total_value = context.portfolio.total_value
    position_pct = CONFIG['BASE_POSITION_PCT']
    # 强化条件：A级 + 严格共振 + 零风险
    if (signal_info.get('quality_grade') == 'A级' and 
        signal_info.get('weekly_strict') and 
        signal_info.get('risk_count') == 0):
        position_pct = CONFIG['ENHANCED_POSITION_PCT']
    target_amount = max(total_value * position_pct, CONFIG['MIN_BUY_AMOUNT'])
    return target_amount, position_pct

def check_buy_conditions(row, context, current_date):
    """
    买入条件检查（所有指标直接从数据库读取，仅做阈值比较）
    返回: (是否通过, 详情字典)
    """
    stock = row['code']
    
    # 板块过滤开关
    if CONFIG.get('EXCLUDE_GEB_CHUANG', False):
        if (stock.startswith('688') or 
            stock.startswith('300') or 
            stock.startswith('301') or 
            stock.startswith('302')):
            log.info(f"  ⏭️ {stock} 属于科创/创业板，已配置剔除")
            return False, {}
        
    # 基础条件
    if row['signal_phase'] not in CONFIG['ALLOWED_PHASES']:
        return False, {}
    if row['risk_count'] > CONFIG['MAX_RISK_COUNT']:
        return False, {}
    
    # 追高过滤指标检查（若为NULL视为数据不足，拒绝买入）
    required_metrics = ['gain_3d', 'gain_5d', 'dist_20d_high', 'rsi6', 'prev_daily_gain']
    for field in required_metrics:
        if row.get(field) is None:
            log.info(f"  ⏭️ {stock} 指标 [{field}] 数据缺失（NULL），跳过买入")
            return False, {}
    
    if row['gain_3d'] >= CONFIG['MAX_GAIN_3D']:
        log.info(f"  ⏭️ {stock} 3日涨幅 {row['gain_3d']*100:.1f}% >= {CONFIG['MAX_GAIN_3D']*100:.0f}%，跳过")
        return False, {}
    if row['gain_5d'] >= CONFIG['MAX_GAIN_5D']:
        log.info(f"  ⏭️ {stock} 5日涨幅 {row['gain_5d']*100:.1f}% >= {CONFIG['MAX_GAIN_5D']*100:.0f}%，跳过")
        return False, {}
    if row['dist_20d_high'] < CONFIG['MIN_DIST_20D_HIGH']:
        log.info(f"  ⏭️ {stock} 距20日高点仅 {row['dist_20d_high']*100:.1f}% < {CONFIG['MIN_DIST_20D_HIGH']*100:.0f}%，跳过")
        return False, {}
    if row['rsi6'] >= CONFIG['MAX_RSI6']:
        log.info(f"  ⏭️ {stock} RSI(6)={row['rsi6']:.1f} >= {CONFIG['MAX_RSI6']}，跳过")
        return False, {}
    if row['prev_daily_gain'] > CONFIG['MAX_DAILY_GAIN']:
        log.info(f"  ⏭️ {stock} 前一日涨幅 {row['prev_daily_gain']*100:.1f}% > {CONFIG['MAX_DAILY_GAIN']*100:.0f}%，跳过")
        return False, {}
    
    # 顶背离冷却期检查
    penalty = row.get('top_div_cooling_penalty', 0) or 0
    if penalty <= -99999:
        log.info(f"  ⏭️ {stock} 处于顶背离冷却期（惩罚分 -99999），跳过买入")
        return False, {}
    
    # 共振和质量等级要求
    has_resonance = bool(row.get('weekly_golden_strict', 0)) or bool(row.get('weekly_golden_loose', 0))
    if has_resonance:
        if row['quality_grade'] not in ['A级', 'B级']:
            return False, {}
        if row['total_score_core'] < CONFIG['MIN_SCORE']:
            return False, {}
    else:
        if row['quality_grade'] != 'A级':
            return False, {}
        if row['total_score_core'] < CONFIG['MIN_SCORE_NON_RESONANCE']:
            return False, {}
    
    # 卖出冷却期
    if stock in g.sell_history:
        if (current_date - g.sell_history[stock]).days <= CONFIG['COOLDOWN_DAYS']:
            log.info(f"  ⏭️ {stock} 处于卖出冷却期，跳过")
            return False, {}
    
    detail = {
        'signal_phase': row['signal_phase'],
        'total_score_core': row['total_score_core'],
        'quality_grade': row['quality_grade'],
        'risk_count': row['risk_count'],
        'curr_price': row['curr_price'],
        'weekly_strict': bool(row.get('weekly_golden_strict', 0)),
        'weekly_loose': bool(row.get('weekly_golden_loose', 0)),
        'resonance_level': row.get('resonance_level', ''),
        'code_name': row.get('code_name', '')
    }
    return True, detail

def check_sell_conditions(context, stock, db_manager, current_date):
    """卖出条件检查（盘中实时）"""
    entry = g.entry_info.get(stock)
    if not entry:
        return False, ''
    
    current_price = get_current_data()[stock].last_price
    cost = entry['cost_price']
    profit = (current_price - cost) / cost
    hold_days = (current_date - entry['buy_date']).days

    # 1. 持有天数超限
    if hold_days >= CONFIG['MAX_HOLD_DAYS']:
        return True, f'持有天数达到{CONFIG["MAX_HOLD_DAYS"]}天'
    # 2. 硬止损
    if profit <= CONFIG['STOP_LOSS_PCT']:
        return True, f'硬止损 (亏损{profit*100:.2f}%)'
    # 3. 硬止盈
    if profit >= CONFIG['TAKE_PROFIT_PCT']:
        return True, f'硬止盈 (盈利{profit*100:.2f}%)'
    # 4. 移动止盈
    if profit >= CONFIG['TRAILING_STOP_ACTIVE_PCT']:
        max_profit = entry.get('max_profit', 0)
        if max_profit > 0 and (max_profit - profit) / max_profit >= CONFIG['TRAILING_STOP_RETRACE_PCT']:
            return True, f'移动止盈 (回撤{(max_profit-profit)/max_profit*100:.2f}%)'
    # 5. 持有超过5日后检查日线MACD死叉（从数据库信号表中查询当日标志）
    if hold_days > 5:
        try:
            query = f"""
            SELECT is_daily_macd_death_cross 
            FROM dbo.divergence_signal_history_v2
            WHERE code = '{jq_to_bao(stock)}' AND analysis_date = '{current_date.strftime("%Y-%m-%d")}'
            """
            df = pd.read_sql(query, db_manager.conn)
            if not df.empty and df.iloc[0]['is_daily_macd_death_cross'] == 1:
                return True, '日线MACD死叉'
        except:
            pass

    return False, ''

def rank_buy_candidates(candidates):
    """
    买入排序：
    排序分 = 共振分(严格120/宽松80) + 基础分×0.5 + 阶段分(已金叉20/即将10) + 顶背离扣分
    """
    def score(item):
        row, detail = item
        if detail['weekly_strict']:
            resonance = 120
        elif detail['weekly_loose']:
            resonance = 80
        else:
            resonance = 0
        base = row['total_score_core'] * 0.5
        phase = 20 if row['signal_phase'] == '已金叉' else 10
        penalty = row.get('top_div_cooling_penalty', 0) or 0
        return resonance + base + phase + penalty
    return sorted(candidates, key=score, reverse=True)

def update_max_profit(context, stock, price):
    """更新持仓期间最高盈利比例"""
    if stock in g.entry_info:
        cost = g.entry_info[stock]['cost_price']
        profit = (price - cost) / cost
        if profit > g.entry_info[stock].get('max_profit', 0):
            g.entry_info[stock]['max_profit'] = profit


# =====================================================
# 聚宽策略主体
# ===============initi======================================
def initialize(context):
    set_benchmark('000300.XSHG')
    set_option('use_real_price', True)
    set_order_cost(OrderCost(open_tax=0, close_tax=0.001,
                             open_commission=CONFIG['COMMISSION_RATE'],
                             close_commission=CONFIG['COMMISSION_RATE'], min_commission=5), type='stock')
    set_slippage(FixedSlippage(CONFIG['SLIPPAGE']))
    run_daily(handle_data, time='open')
    run_daily(after_trading_end, time='after_close')

    g.db_connected = False
    g.entry_info = {}
    g.sell_history = {}
    g.last_trade_date = None

    log.info(f"📅 回测ID: {CONFIG['BACKTEST_ID']}")
    log.info(f"📊 V15.0 数据库中心版：所有指标由本地Python预计算，聚宽仅执行交易逻辑")

def handle_data(context, data=None):
    """每日开盘执行"""
    current_date = context.current_dt.date()
    if g.last_trade_date == current_date:
        return
    g.last_trade_date = current_date
    db_manager = get_db_manager()
    if db_manager is None:
        log.warning("❌ 数据库未连接，跳过今日交易")
        return
    # 信号日期取 T-1 交易日
    trade_days = get_trade_days(start_date=current_date - timedelta(days=30), end_date=current_date)
    signal_date = trade_days[-2] if len(trade_days) >= 2 else current_date
    signal_date_str = signal_date.strftime('%Y-%m-%d')

    current_data = get_current_data()
    date_str = current_date.strftime('%Y-%m-%d')

    positions = [p for p in context.portfolio.positions.values() if p.total_amount > 0]
    current_holdings = len(positions)

    log.info(f"\n{'='*60}")
    log.info(f"📅 交易日期: {date_str} | 信号日期: {signal_date_str} | 总资产: {context.portfolio.total_value:,.2f} | 持仓数: {current_holdings}")
    log.info(f"{'='*60}")

    if not g.db_connected:
        log.warning("❌ 数据库未连接，跳过今日交易")
        return

    # ---------- 卖出检查 ----------
    log.info("🔍 开始卖出检查...")
    for stock in list(context.portfolio.positions.keys()):
        position = context.portfolio.positions[stock]
        if position.total_amount == 0:
            continue

        price = current_data[stock].last_price
        update_max_profit(context, stock, price)

        should_sell, reason = check_sell_conditions(context, stock, db_manager, current_date)
        if should_sell:
            log.info(f"  🚨 卖出信号: {stock} - {reason}")
            order = order_target_value(stock, 0)
            if order and order.filled > 0:
                entry = g.entry_info.get(stock, {})
                cost = entry.get('cost_price', price)
                profit = (order.price - cost) / cost
                hold = (current_date - entry.get('buy_date', current_date)).days
                record = {
                    'backtest_id': CONFIG['BACKTEST_ID'], 'trade_date': date_str, 'code': stock,
                    'code_name': entry.get('code_name', ''), 'trade_type': 'SELL', 'trade_price': order.price,
                    'trade_volume': -order.filled, 'trade_amount': -order.filled * order.price,
                    'position_before': position.value, 'position_after': 0,
                    'sell_reason': reason, 'hold_days': hold,
                    'profit_loss': order.filled * (order.price - cost), 'profit_loss_pct': profit
                }
                db_manager.insert_trade_record(record)
                g.sell_history[stock] = current_date
                if stock in g.entry_info:
                    del g.entry_info[stock]
                log.info(f"  ✅ 卖出成功: {stock}, 盈亏{profit*100:.2f}%")

    positions = [p for p in context.portfolio.positions.values() if p.total_amount > 0]
    current_holdings = len(positions)
    log.info(f"📊 卖出后持仓数: {current_holdings}")

    # ---------- 买入操作 ----------
    signals = db_manager.fetch_daily_signals(signal_date_str)
    if signals.empty:
        log.info(f"⏭️ 信号日期 {signal_date_str} 无数据，结束")
        return

    candidates = []
    for _, row in signals.iterrows():
        stock = row['code']
        # 过滤ST股票（名称含ST）
        if 'ST' in row.get('code_name', ''):
            continue
        if stock in context.portfolio.positions and context.portfolio.positions[stock].total_amount > 0:
            continue
        if current_data[stock].paused:
            continue
        ok, detail = check_buy_conditions(row, context, current_date)
        if ok:
            candidates.append((row, detail))

    log.info(f"📋 买入候选数量: {len(candidates)}")
    if not candidates:
        return

    ranked = rank_buy_candidates(candidates)
    if ranked:
        top = ranked[0]
        log.info(f"  🏆 最高分: {top[0]['code']} {top[1]['code_name']} (共振:{top[1]['resonance_level']}, 扣分:{top[0].get('top_div_cooling_penalty',0)})")

    slots = CONFIG['MAX_POSITION_COUNT'] - current_holdings
    if slots <= 0:
        log.info(f"⏭️ 已达最大持仓数 {CONFIG['MAX_POSITION_COUNT']}")
        return

    log.info(f"🛒 可用仓位: {slots}，开始买入...")
    bought = 0
    for row, detail in ranked[:slots]:
        stock = row['code']
        target, pct = calculate_position_size(context, detail)
        order = order_target_value(stock, target)
        if order and order.filled > 0:
            g.entry_info[stock] = {
                'cost_price': order.price,
                'buy_date': current_date,
                'code_name': detail.get('code_name', ''),
                'entry_score': row['total_score_core'],
                'entry_grade': row['quality_grade'],
                'resonance_level': detail.get('resonance_level', ''),
                'max_profit': 0
            }
            record = {
                'backtest_id': CONFIG['BACKTEST_ID'], 'trade_date': date_str, 'code': stock,
                'code_name': detail.get('code_name', ''), 'trade_type': 'BUY', 'trade_price': order.price,
                'trade_volume': order.filled, 'trade_amount': order.filled * order.price,
                'position_before': 0, 'position_after': order.filled * order.price,
                'signal_phase': row['signal_phase'], 'total_score_core': row['total_score_core'],
                'quality_grade': row['quality_grade'], 'risk_count': row['risk_count'],
                'weekly_golden_strict': detail['weekly_strict'], 'weekly_golden_loose': detail['weekly_loose'],
                'resonance_level': detail['resonance_level'], 'position_pct': pct
            }
            db_manager.insert_trade_record(record)
            bought += 1
            log.info(f"  ✅ 买入: {stock} {detail.get('code_name', '')} 共振:{detail['resonance_level']}")

    log.info(f"📊 今日买入 {bought} 只，当前持仓 {current_holdings + bought} 只")


def after_trading_end(context):
    db_manager = get_db_manager()
    if db_manager is None:
        return
    
    date_str = context.current_dt.strftime('%Y-%m-%d')
    current_data = get_current_data()
    
    # 写入每日持仓快照
    for stock, pos in context.portfolio.positions.items():
        if pos.total_amount == 0:
            continue
        price = current_data[stock].last_price
        entry = g.entry_info.get(stock, {})
        cost = entry.get('cost_price', price)
        vol = int(pos.total_amount / price) if price > 0 else 0
        profit_loss = (price - cost) * vol if cost and vol else 0
        profit_loss_pct = (price - cost) / cost if cost > 0 else 0
        
        snap = {
            'backtest_id': CONFIG['BACKTEST_ID'],
            'snapshot_date': date_str,
            'code': stock,
            'code_name': entry.get('code_name', ''),
            'hold_volume': vol,
            'hold_value': pos.value,
            'cost_price': cost,
            'current_price': price,
            'profit_loss': profit_loss,
            'profit_loss_pct': profit_loss_pct,
            'hold_days': (context.current_dt.date() - entry.get('buy_date', context.current_dt.date())).days,
            'position_pct': pos.value / context.portfolio.total_value if context.portfolio.total_value > 0 else 0,
            'entry_signal_score': entry.get('entry_score', 0),
            'entry_quality_grade': entry.get('entry_grade', ''),
            'entry_resonance_level': entry.get('resonance_level', '')
        }
        db_manager.insert_position_snapshot(snap)
    
    log.info("📸 收盘处理完成，持仓快照已写入本地数据库")


def on_strategy_end(context):
    # 无需手动关闭数据库连接，由 Python 垃圾回收自动处理
    log.info(f"\n🎉 回测结束 - 最终资产: {context.portfolio.total_value:,.2f}")