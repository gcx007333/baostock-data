#PE从负到小到大 持仓3 顶背离拒绝 20250811-20260424
# -*- coding: utf-8 -*-
"""
================================================================================
策略名称：周线高6纯因子测试策略（PE排序版 V2.1）
适用平台：聚宽 (JoinQuant) + 本地 SQL Server 数据库
更新日期：2026-05-13

【核心逻辑】
1. 纯因子测试：仅基于周五高6信号选股，按PE升序（低PE优先）排序。
2. 信号源：本地 weekly_high7_signal 表，JOIN kline_daily 获取当日PE。
3. 仓位：等权分配，每只仓位 = 1 / N。
4. 卖出：持有完整一周，次周五尾盘无条件清仓。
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
    try:
        content = read_file('db_config.json')
        config = json.loads(content)
        return {'host': config['DB_HOST'], 'password': config['DB_PASSWORD']}
    except Exception as e:
        log.error(f"读取db_config.json失败: {e}")
        return {'host': '', 'password': ''}

credentials = get_db_credentials()

CONFIG = {
    'DB_HOST': credentials['host'],
    'DB_PORT': '1433',
    'DB_NAME': 'BaostockData',
    'DB_USER': 'sa',
    'DB_PASSWORD': credentials['password'],
    'BACKTEST_ID': 'high6_pe_v2_1_' + datetime.now().strftime('%Y%m%d_%H%M%S'),

    # ---------- 通用 ----------
    'MIN_BUY_AMOUNT': 5000,

    # ---------- 纯因子测试参数 ----------
    'MAX_POSITIONS': 3,            # 每周最大持仓数（可调）
    'LOW_PRICE': 0,                # 最低股价过滤

    # 交易成本
    'COMMISSION_RATE': 0.00025,
    'SLIPPAGE': 0.001,

    'MAX_WEEKLY_GAIN': 20,
    'EXCLUDE_GEB_CHUANG': True,   # 过滤科创板和创业板
}

# =====================================================
# 代码转换工具
# =====================================================
def bao_to_jq(code):
    if not isinstance(code, str): return code
    if code.startswith('sh.'): return code[3:] + '.XSHG'
    if code.startswith('sz.'): return code[3:] + '.XSHE'
    return code

def jq_to_bao(code):
    if not isinstance(code, str): return code
    if code.endswith('.XSHG'): return 'sh.' + code.replace('.XSHG', '')
    if code.endswith('.XSHE'): return 'sz.' + code.replace('.XSHE', '')
    return code

# =====================================================
# 数据库管理类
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

    def fetch_weekly_high6_signals(self, friday_str):
        # 构建板块过滤条件
        exclude_condition = ""
        if CONFIG.get('EXCLUDE_GEB_CHUANG', False):
            exclude_condition = """
                AND s.code NOT LIKE 'sh.688%' 
                AND s.code NOT LIKE 'sz.300%' 
                AND s.code NOT LIKE 'sz.301%' 
                AND s.code NOT LIKE 'sz.302%'
            """
        query = f"""
        SELECT s.*, k.peTTM
        FROM dbo.weekly_high7_signal s
        LEFT JOIN dbo.kline_daily k ON s.code = k.code AND k.[date] = '{friday_str}'
        LEFT JOIN dbo.top_divergence_snapshot td ON s.code = td.code AND td.analysis_date = '{friday_str}'
        LEFT JOIN dbo.kline_daily kd ON td.code = kd.code AND kd.[date] = td.second_high_date
        WHERE s.analysis_date = '{friday_str}'
          AND (s.curr_price >= {CONFIG['LOW_PRICE']} OR s.curr_price IS NULL)
          AND s.code_name NOT LIKE '%ST%'
          {exclude_condition}
          AND (
              td.code IS NULL
              OR (td.is_new_top_divergence = 0 AND td.days_since_top > 10)
              OR (s.curr_price > kd.[close] AND kd.[close] IS NOT NULL)
          )
        """
        try:
            df = pd.read_sql(query, self.conn)
            total_sql = len(df)
            log.info(f"📩 SQL查询结果: {total_sql} 条")

            df['code'] = df['code'].apply(bao_to_jq)
            valid_codes = get_all_securities(['stock']).index.tolist()
            df = df[df['code'].isin(valid_codes)]
            log.info(f"📊 聚宽股票池过滤后: {len(df)} 条 (原始{total_sql}条)")
            return df
        except Exception as e:
            log.error(f"获取高6信号失败: {str(e)}")
            return pd.DataFrame()

    def insert_trade_record(self, record):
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
                0, 0,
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

def get_db_manager():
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
# 选股逻辑：负PE优先，正PE从小到大（含详细日志）
# =====================================================
def select_top_stocks(signals_df, max_count):
    """按PE排序，返回选中股票，同时输出PE分布和前三详情"""
    df = signals_df.copy()
    total = len(df)
    pe_positive = (df['peTTM'] > 0).sum()
    pe_negative = (df['peTTM'] < 0).sum()
    pe_missing = df['peTTM'].isna().sum()
    log.info(f"🔢 PE分布: 总数{total} | 正PE {pe_positive} | 负PE {pe_negative} | 缺失 {pe_missing}")

    df['pe_valid'] = df['peTTM'].apply(lambda x: 0 if pd.notna(x) and x > 0 else 1)
    df['pe_sort'] = df.apply(
        lambda row: row['peTTM'] if row['pe_valid'] == 0
        else (-abs(row['peTTM']) if pd.notna(row['peTTM']) else -99999),
        axis=1
    )
    df.sort_values(['pe_valid', 'pe_sort'], ascending=[False, True], inplace=True)
    selected = df.head(max_count)

    if len(selected) > 0:
        top_info = []
        for _, srow in selected.iterrows():
            code = srow.get('code', '?')
            pe = srow.get('peTTM', 'N/A')
            gain = srow.get('prev_weekly_gain', 'N/A')
            top_info.append(f"{code}(PE:{pe}, 涨幅:{gain})")
        log.info(f"🏆 排序前三: {'; '.join(top_info)}")
    else:
        log.info("🏆 无选中股票")
    return selected

# =====================================================
# 聚宽策略主体
# =====================================================
def initialize(context):
    set_benchmark('000300.XSHG')
    set_option('use_real_price', True)
    set_order_cost(OrderCost(open_tax=0, close_tax=0.001,
                             open_commission=CONFIG['COMMISSION_RATE'],
                             close_commission=CONFIG['COMMISSION_RATE'], min_commission=5), type='stock')
    set_slippage(FixedSlippage(CONFIG['SLIPPAGE']))
    run_daily(handle_data, time='open')
    run_daily(weekly_clean, time='14:55')
    run_daily(after_trading_end, time='after_close')

    g.db_connected = False
    g.entry_info = {}
    g.sell_history = {}
    g.last_trade_date = None
    g.last_signal_date = None
    log.info(f"📅 回测ID: {CONFIG['BACKTEST_ID']}")

def weekly_clean(context):
    """周五尾盘无条件清仓"""
    current_date = context.current_dt.date()
    if current_date.weekday() != 4: return
    db_manager = get_db_manager()
    if db_manager is None: return
    current_data = get_current_data()
    date_str = current_date.strftime('%Y-%m-%d')
    for stock in list(context.portfolio.positions.keys()):
        position = context.portfolio.positions[stock]
        if position.total_amount == 0: continue
        entry = g.entry_info.get(stock, {})
        if entry.get('strategy') != 'high6': continue
        price = current_data[stock].last_price
        
        # 科创板保护限价
        if stock.startswith('688'):
            order = order_target_value(stock, 0, MarketOrderStyle(limit_price=price * 0.98))
        else:
            order = order_target_value(stock, 0)
        
        if order and order.filled > 0:
            cost = entry.get('cost_price', price)
            profit = (order.price - cost) / cost
            hold = (current_date - entry.get('buy_date', current_date)).days
            record = {
                'backtest_id': CONFIG['BACKTEST_ID'], 'trade_date': date_str, 'code': stock,
                'code_name': entry.get('code_name', ''), 'trade_type': 'SELL', 'trade_price': order.price,
                'trade_volume': -order.filled, 'trade_amount': -order.filled * order.price,
                'position_before': position.value, 'position_after': 0,
                'signal_phase': '', 'total_score_core': 0, 'quality_grade': '', 'risk_count': 0,
                'weekly_golden_strict': 0, 'weekly_golden_loose': 0, 'resonance_level': 'HIGH6',
                'position_pct': position.value / context.portfolio.total_value if context.portfolio.total_value > 0 else 0,
                'sell_reason': '周五定时清仓', 'hold_days': hold,
                'profit_loss': order.filled * (order.price - cost), 'profit_loss_pct': profit
            }
            db_manager.insert_trade_record(record)
            del g.entry_info[stock]
            log.info(f"  ✅ 卖出: {stock}, 盈亏{profit*100:.2f}%")
            
def handle_data(context, data=None):
    current_date = context.current_dt.date()
    if g.last_trade_date == current_date: return
    g.last_trade_date = current_date

    db_manager = get_db_manager()
    if db_manager is None: return

    current_data = get_current_data()
    date_str = current_date.strftime('%Y-%m-%d')

    # 获取最近周五信号
    friday_signal = None
    try:
        query = f"SELECT MAX(analysis_date) AS signal_date FROM weekly_high7_signal WHERE analysis_date <= '{date_str}'"
        df_fri = pd.read_sql(query, db_manager.conn)
        if not df_fri.empty and pd.notna(df_fri.iloc[0]['signal_date']):
            friday_signal = pd.to_datetime(df_fri.iloc[0]['signal_date']).date()
    except: pass

    if friday_signal is None or (current_date - friday_signal).days > 5 or friday_signal.weekday() != 4:
        friday_signal = None
    signal_str = friday_signal.strftime('%Y-%m-%d') if friday_signal else None

    if signal_str is None: return
    if hasattr(g, 'last_signal_date') and g.last_signal_date == friday_signal:
        return

    trade_days = get_trade_days(friday_signal, current_date)
    if len(trade_days) != 2: return

    signals = db_manager.fetch_weekly_high6_signals(signal_str)
    if signals.empty: return

    selected = select_top_stocks(signals, CONFIG['MAX_POSITIONS'])
    log.info(f"📌 本周选中 {len(selected)} 只股票")

    total_value = context.portfolio.total_value
    single_pct = 1.0 / len(selected) if len(selected) > 0 else 0
    target_amount = max(total_value * single_pct, CONFIG['MIN_BUY_AMOUNT'])

    bought = 0
    for _, row in selected.iterrows():
        stock = row['code']
        if stock in context.portfolio.positions and context.portfolio.positions[stock].total_amount > 0:
            continue
        if current_data[stock].paused: continue

        # 科创板保护限价
        current_price = current_data[stock].last_price
        if stock.startswith('688'):
            order = order_target_value(stock, target_amount,
                                       MarketOrderStyle(limit_price=current_price * 1.02))
        else:
            order = order_target_value(stock, target_amount)

        if order and order.filled > 0:
            entry_info = {
                'cost_price': order.price,
                'buy_date': current_date,
                'code_name': row.get('code_name', ''),
                'entry_score': 0, 'entry_grade': '', 'entry_type': 'high6',
                'first_ma5_date': None, 'max_profit': 0,
                'strategy': 'high6', 'resonance': 'HIGH6',
            }
            g.entry_info[stock] = entry_info
            record = {
                'backtest_id': CONFIG['BACKTEST_ID'], 'trade_date': date_str, 'code': stock,
                'code_name': row.get('code_name', ''), 'trade_type': 'BUY', 'trade_price': order.price,
                'trade_volume': order.filled, 'trade_amount': order.filled * order.price,
                'position_before': 0, 'position_after': order.filled * order.price,
                'signal_phase': '', 'total_score_core': 0, 'quality_grade': '', 'risk_count': 0,
                'resonance_level': 'HIGH6', 'position_pct': single_pct
            }
            db_manager.insert_trade_record(record)
            bought += 1
            log.info(f"  ✅ 买入: {stock} {row.get('code_name','')} | PE={row.get('peTTM','N/A')} | 涨幅={row.get('prev_weekly_gain','N/A')} | 仓位{single_pct*100:.1f}%")

    g.last_signal_date = friday_signal
    log.info(f"📊 今日买入 {bought} 只")

def after_trading_end(context):
    db_manager = get_db_manager()
    if db_manager is None: return
    current_date = context.current_dt.date()
    current_data = get_current_data()
    for stock, pos in context.portfolio.positions.items():
        if pos.total_amount == 0: continue
        entry = g.entry_info.get(stock, {})
        if entry.get('strategy') != 'high6': continue
        price = current_data[stock].last_price
        cost = entry.get('cost_price', price)
        vol = int(pos.total_amount / price) if price > 0 else 0
        profit_loss = (price - cost) * vol if cost and vol else 0
        profit_loss_pct = (price - cost) / cost if cost > 0 else 0
        snap = {
            'backtest_id': CONFIG['BACKTEST_ID'],
            'snapshot_date': current_date.strftime('%Y-%m-%d'),
            'code': stock, 'code_name': entry.get('code_name', ''),
            'hold_volume': vol, 'hold_value': pos.value,
            'cost_price': cost, 'current_price': price,
            'profit_loss': profit_loss, 'profit_loss_pct': profit_loss_pct,
            'hold_days': (current_date - entry.get('buy_date', current_date)).days,
            'position_pct': pos.value / context.portfolio.total_value if context.portfolio.total_value > 0 else 0,
            'entry_signal_score': entry.get('entry_score', 0),
            'entry_quality_grade': entry.get('entry_grade', ''),
            'entry_resonance_level': 'HIGH6'
        }
        db_manager.insert_position_snapshot(snap)
    log.info("📸 持仓快照写入")

def on_strategy_end(context):
    log.info(f"\n🎉 回测结束 - 最终资产: {context.portfolio.total_value:,.2f}")