# -*- coding: utf-8 -*-
"""
实盘前排序脚本（V5.0 日线底背离策略专用 · 含指数详细排名）
用法：python rank_signals_for_today.py [--date 2026-05-05]
     默认处理最近一个交易日（以上证指数为准）
新增：指数底背离强度排名，并展示与个股一致的加减分明细
优化：批量处理硬过滤，避免逐条查询数据库
"""

import argparse
import configparser
import csv
import os
from datetime import datetime, timedelta, date
import time
import pandas as pd
import pymssql
from sqlalchemy import create_engine
import logging

# 配置日志 - 同时输出到控制台和文件
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),  # 控制台输出
        logging.FileHandler('rank_signals.log', encoding='utf-8')  # 文件输出
    ]
)
logger = logging.getLogger(__name__)

# =====================================================
# 配置常量（与聚宽 CONFIG 保持一致）
# =====================================================
RESONANCE_STRICT_BONUS = 30
RESONANCE_LOOSE_BONUS = 15
MA_PULLBACK_RATIO = 0.99                # 回撤触及比例（高点>=均线*0.99）
MAX_MA5_DEVIATION_PCT = 0.05            # 多头排列时股价超过5日线的比例上限（5%）
MIN_SORT_SCORE = 20                     # 最低排序总分，低于此值不纳入推荐
MIN_BASE_SCORE = 25                     # 最低基础得分，低于此值不纳入推荐

# =====================================================
# 数据库连接
# =====================================================
def load_config():
    config = configparser.ConfigParser()
    config_path = os.path.join(os.path.dirname(__file__), '..', 'src', 'config.ini')
    config.read(config_path, encoding='utf-8')
    return {
        'host': config.get('sqlserver', 'server'),
        'port': 1433,
        'database': config.get('sqlserver', 'database'),
        'user': config.get('sqlserver', 'username'),
        'password': config.get('sqlserver', 'password')
    }

def get_engine():
    cfg = load_config()
    return create_engine(
        f"mssql+pymssql://{cfg['user']}:{cfg['password']}@{cfg['host']}:{cfg['port']}/{cfg['database']}",
        connect_args={'autocommit': True}
    )

def read_sql(query, engine):
    logger.debug(f"执行查询: {query[:200]}...")
    start_time = time.time()
    result = pd.read_sql(query, engine)
    elapsed = time.time() - start_time
    logger.debug(f"查询完成，返回 {len(result)} 行，耗时 {elapsed:.2f}秒")
    return result

# =====================================================
# 批量硬过滤函数（性能优化版 + 详细日志）
# =====================================================
def batch_check_filters(stock_df, signal_date_str, engine):
    """批量检查个股硬过滤条件"""
    if stock_df.empty:
        return stock_df
    
    total_count = len(stock_df)
    logger.info(f"🔄 开始批量硬过滤，共 {total_count} 只个股...")
    
    # 第1步：基本检查（DataFrame层面，很快）
    logger.info("[步骤1/4] 基本条件检查（low_date_2nd、顶背离冷却期）...")
    start_time = time.time()
    
    valid_mask = pd.Series(True, index=stock_df.index)
    skip_reasons = pd.Series('', index=stock_df.index)
    
    # 检查 low_date_2nd 是否缺失
    low_date_missing = stock_df['low_date_2nd'].isna()
    valid_mask[low_date_missing] = False
    skip_reasons[low_date_missing] = 'low_date_2nd缺失'
    
    # 检查顶背离冷却期
    penalty_mask = stock_df['top_div_cooling_penalty'].notna() & (stock_df['top_div_cooling_penalty'] <= -99999)
    valid_mask[penalty_mask] = False
    skip_reasons[penalty_mask] = '顶背离冷却期'
    
    elapsed = time.time() - start_time
    passed_count = valid_mask.sum()
    filtered_count = total_count - passed_count
    logger.info(f"  ✓ 基本检查完成: {passed_count} 通过, {filtered_count} 过滤 (耗时 {elapsed:.2f}秒)")
    
    # 统计过滤原因
    for reason in skip_reasons.unique():
        if reason:
            count = (skip_reasons == reason).sum()
            logger.info(f"    - {reason}: {count} 只")
    
    # 第2步：构建查询条件并执行查询
    logger.info("[步骤2/4] 批量查询首次站上5日线数据...")
    start_time = time.time()
    
    remaining_codes = stock_df.loc[valid_mask, ['code', 'low_date_2nd']]
    logger.info(f"  待检查: {len(remaining_codes)} 只股票")
    
    # 分批构建查询（避免SQL太长）
    batch_size = 500
    total_batches = (len(remaining_codes) + batch_size - 1) // batch_size
    
    for batch_idx in range(0, len(remaining_codes), batch_size):
        batch = remaining_codes.iloc[batch_idx:batch_idx+batch_size]
        batch_num = batch_idx // batch_size + 1
        
        conditions = []
        for _, row in batch.iterrows():
            code = row['code']
            low_date = row['low_date_2nd']
            low_date_str = low_date.strftime('%Y-%m-%d') if hasattr(low_date, 'strftime') else str(low_date)
            conditions.append(f"(code = '{code}' AND date > '{low_date_str}' AND date < '{signal_date_str}')")
        
        if not conditions:
            continue
        
        logger.info(f"  批次 {batch_num}/{total_batches}: 查询 {len(conditions)} 只股票...")
        
        batch_query = f"""
            SELECT code, date, [close], ma5
            FROM kline_daily
            WHERE {' OR '.join(conditions)}
            ORDER BY code, date
        """
        
        query_start = time.time()
        df_ma5 = read_sql(batch_query, engine)
        query_time = time.time() - query_start
        logger.info(f"    查询返回 {len(df_ma5)} 行数据 (耗时 {query_time:.2f}秒)")
        
        if not df_ma5.empty:
            filtered_in_batch = 0
            for code, group in df_ma5.groupby('code'):
                valid_data = group['ma5'].notna()
                if valid_data.any():
                    above_ma5 = (group.loc[valid_data, 'close'] > group.loc[valid_data, 'ma5']).any()
                    if above_ma5:
                        idx = stock_df[stock_df['code'] == code].index
                        valid_mask[idx] = False
                        skip_reasons[idx] = '非首次站上5日线'
                        filtered_in_batch += 1
            
            logger.info(f"    本批过滤 {filtered_in_batch} 只 (非首次站上5日线)")
    
    elapsed = time.time() - start_time
    current_passed = valid_mask.sum()
    logger.info(f"  ✓ 首次站上5日线检查完成: {current_passed} 通过 (总耗时 {elapsed:.2f}秒)")
    
    # 第3步：查询被动站上和多头排列
    logger.info("[步骤3/4] 批量查询被动站上和多头排列数据...")
    start_time = time.time()
    
    signal_codes = stock_df.loc[valid_mask, 'code'].tolist()
    logger.info(f"  待检查: {len(signal_codes)} 只股票")
    
    if signal_codes:
        batch_size = 500
        total_batches = (len(signal_codes) + batch_size - 1) // batch_size
        
        for batch_idx in range(0, len(signal_codes), batch_size):
            batch_codes = signal_codes[batch_idx:batch_idx+batch_size]
            batch_codes_str = ','.join([f"'{c}'" for c in batch_codes])
            batch_num = batch_idx // batch_size + 1
            
            logger.info(f"  批次 {batch_num}/{total_batches}: 查询 {len(batch_codes)} 只股票...")
            
            query_passive = f"""
                SELECT a.code, a.[close], a.[open], a.pctChg, a.ma5, b.ma5 AS prev_ma5,
                       a.ma10, a.ma20, a.ma30, a.ma60
                FROM kline_daily a
                CROSS APPLY (
                    SELECT TOP 1 ma5 FROM kline_daily
                    WHERE code = a.code AND date < a.date
                    ORDER BY date DESC
                ) b
                WHERE a.code IN ({batch_codes_str}) AND a.date = '{signal_date_str}'
            """
            
            query_start = time.time()
            df_passive = read_sql(query_passive, engine)
            query_time = time.time() - query_start
            logger.info(f"    查询返回 {len(df_passive)} 行数据 (耗时 {query_time:.2f}秒)")
            
            if not df_passive.empty:
                passive_filtered = 0
                multima_filtered = 0
                
                for _, row_pas in df_passive.iterrows():
                    code = row_pas['code']
                    idx = stock_df[stock_df['code'] == code].index
                    
                    if len(idx) == 0:
                        continue
                    
                    # 检查被动站上
                    pct = row_pas['pctChg']
                    if pct is not None and not pd.isna(pct):
                        pct = pct / 100.0
                        ma5_val = row_pas['ma5']
                        prev_ma5 = row_pas['prev_ma5']
                        if pd.notna(ma5_val) and pd.notna(prev_ma5):
                            if pct < 0 and ma5_val < prev_ma5:
                                if valid_mask[idx].all():
                                    valid_mask[idx] = False
                                    skip_reasons[idx] = '被动站上'
                                    passive_filtered += 1
                                    continue
                    
                    # 检查多头排列偏离过大
                    ma_values = [row_pas['ma10'], row_pas['ma20'], row_pas['ma30'], row_pas['ma60']]
                    if all(pd.notna(m) for m in ma_values):
                        if all(row_pas['ma5'] > m for m in ma_values):
                            if row_pas['close'] > row_pas['ma5'] * (1 + MAX_MA5_DEVIATION_PCT):
                                if valid_mask[idx].all():
                                    valid_mask[idx] = False
                                    skip_reasons[idx] = '多头排列偏离过大'
                                    multima_filtered += 1
                
                logger.info(f"    本批过滤: {passive_filtered} (被动站上), {multima_filtered} (多头排列偏离)")
    
    elapsed = time.time() - start_time
    final_passed = valid_mask.sum()
    logger.info(f"  ✓ 被动站上/多头排列检查完成: {final_passed} 通过 (耗时 {elapsed:.2f}秒)")
    
    # 最终统计
    total_filtered = total_count - final_passed
    logger.info(f"")
    logger.info(f"{'='*60}")
    logger.info(f"硬过滤完成统计:")
    logger.info(f"  总数: {total_count}")
    logger.info(f"  通过: {final_passed} ({final_passed/total_count*100:.1f}%)")
    logger.info(f"  过滤: {total_filtered} ({total_filtered/total_count*100:.1f}%)")
    
    # 输出过滤原因统计
    reason_counts = skip_reasons[skip_reasons != ''].value_counts()
    if not reason_counts.empty:
        logger.info(f"  过滤原因分布:")
        for reason, count in reason_counts.items():
            logger.info(f"    - {reason}: {count} 只")
    
    logger.info(f"{'='*60}")
    
    return stock_df[valid_mask]


# =====================================================
# 细节得分计算（完全复刻 V5.0 策略，指数和个股通用）
# =====================================================
def compute_detail_scores(row, kline_dict):
    # 共振加分（沿用原有字段）
    base = row.get('total_score_core', 0) or 0
    if row.get('weekly_golden_strict'):
        bonus = RESONANCE_STRICT_BONUS
    elif row.get('weekly_golden_loose'):
        bonus = RESONANCE_LOOSE_BONUS
    else:
        bonus = 0

    amp_score = 0
    low1 = row.get('low_price_1st')
    low2 = row.get('low_price_2nd')
    if low1 and low2 and low1 > 0:
        decline_pct = (low1 - low2) / low1
        if decline_pct > 0.05:
            amp_score = 10
        elif decline_pct < 0.005:
            amp_score = -10

    penalty_dif = 0
    curr_dif = row.get('curr_dif')
    low_dif_2nd = row.get('low_dif_2nd')
    if curr_dif is not None and low_dif_2nd is not None and curr_dif <= low_dif_2nd:
        penalty_dif = -30

    penalty_fast1 = 0
    start1 = row.get('low_1st_start')
    end1 = row.get('low_1st_end')
    if start1 is not None and end1 is not None:
        try:
            if (pd.Timestamp(end1) - pd.Timestamp(start1)).days < 5:
                penalty_fast1 = -10
        except:
            pass

    penalty_fast2 = 0
    start2 = row.get('low_2nd_start')
    end2 = row.get('low_2nd_end')
    death2 = row.get('death_date_2nd')
    if start2 is not None and end2 is not None and death2 is not None:
        try:
            if (pd.Timestamp(end2) - pd.Timestamp(start2)).days < 5:
                penalty_fast2 = -10
        except:
            pass

    penalty_rebound = 0
    curr_price = row.get('curr_price')
    low2_price = row.get('low_price_2nd')
    if curr_price and low2_price and low2_price > 0:
        rise_pct = (curr_price - low2_price) / low2_price
        if rise_pct > 0.10:
            penalty_rebound = -20
        elif rise_pct > 0.06:
            penalty_rebound = -10

    penalty_ma120 = 0
    penalty_ma60 = 0
    ma5_val = None
    code_bao = row['code']
    kdf = kline_dict.get(code_bao)
    if kdf is not None:
        t1_high = kdf['high']
        close = kdf['close']
        ma120 = kdf.get('ma120')
        ma60 = kdf.get('ma60')
        ma5_val = kdf.get('ma5')
        if pd.notna(t1_high) and pd.notna(ma120) and ma120 > 0 and t1_high >= ma120 * MA_PULLBACK_RATIO and close <= ma120:
            penalty_ma120 = -20
        if pd.notna(t1_high) and pd.notna(ma60) and ma60 > 0 and t1_high >= ma60 * MA_PULLBACK_RATIO and close <= ma60:
            penalty_ma60 = -10
    
    volume_score = 0
    if kdf is not None:
        t1_volume = kdf.get('volume')
        prev_volume = kdf.get('prev_volume')
        if t1_volume is not None and prev_volume is not None and pd.notna(prev_volume) and pd.notna(t1_volume):
            try:
                if float(prev_volume) > 0 and float(t1_volume) > float(prev_volume) * 1.5:
                    volume_score = 15
            except (TypeError, ValueError):
                pass
    
    ma5_score = 0
    if curr_price and ma5_val and ma5_val > 0 and curr_price > ma5_val:
        if curr_price > ma5_val * 1.005:
            ma5_score += 10
        low2_price = row.get('low_price_2nd')
        if low2_price is not None and curr_price < low2_price:
            ma5_score -= 20

    total = (base + bonus + amp_score + penalty_dif + penalty_fast1 + penalty_fast2 +
             penalty_rebound + penalty_ma120 + penalty_ma60 + ma5_score + volume_score)

    return {
        '基础分': base,
        '共振加分': bonus,
        '背离幅度': amp_score,
        'DIF逆转扣分': penalty_dif,
        '第一区间过快扣分': penalty_fast1,
        '第二区间过快扣分': penalty_fast2,
        '反弹扣分': penalty_rebound,
        '120线回撤扣分': penalty_ma120,
        '60线回撤扣分': penalty_ma60,
        '5日线得分': ma5_score,
        '成交量加分': volume_score,
        '总分': total
    }

# =====================================================
# 主程序
# =====================================================
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--date', type=str, default=None, help='信号日期，默认最近交易日')
    args = parser.parse_args()

    logger.info(f"=== 程序启动 ===")
    
    engine = get_engine()

    if args.date:
        signal_date = pd.to_datetime(args.date).date()
    else:
        q_sh = "SELECT MAX(date) FROM kline_daily WHERE code='sh.000001'"
        recent = read_sql(q_sh, engine)
        if not recent.empty:
            signal_date = pd.to_datetime(recent.iloc[0,0]).date()
        else:
            logger.error("无法确定信号日期，请手动指定 --date")
            return

    signal_date_str = signal_date.strftime('%Y-%m-%d')
    logger.info(f"📅 信号日期: {signal_date_str}")

    output_dir = r'D:\projects\Baostock-data\results\advices'
    os.makedirs(output_dir, exist_ok=True)
    index_file = os.path.join(output_dir, f'index_advice_{signal_date_str}.csv')
    stock_file = os.path.join(output_dir, f'stock_advice_{signal_date_str}.csv')

    # ---------- 读取全部日线信号（包含指数） ----------
    logger.info("📊 读取信号数据...")
    daily_query = f"""
    SELECT code, code_name, total_score_core, weekly_golden_strict, weekly_golden_loose,
           low_price_1st, low_price_2nd, curr_price,
           low_dif_2nd, curr_dif,
           low_1st_start, low_1st_end, low_2nd_start, low_2nd_end,
           death_date_2nd, top_div_cooling_penalty, low_date_2nd
    FROM divergence_signal_history_v2
    WHERE analysis_date = '{signal_date_str}'
      AND curr_price >= 4
      AND code_name NOT LIKE '%ST%'
    """
    all_df = read_sql(daily_query, engine)
    logger.info(f"全部信号: {len(all_df)} 条")

    if all_df.empty:
        logger.warning("无信号")
        return

    # ---------- 分离指数与个股 ----------
    is_index = all_df['code'].str.startswith(('sh.000', 'sz.399'))
    index_df = all_df[is_index].copy()
    stock_df = all_df[~is_index].copy()
    logger.info(f"指数信号: {len(index_df)} 条, 个股信号: {len(stock_df)} 条")

    # ---------- 批量获取信号日当天所有股票的K线（含前一日成交量） ----------
    logger.info("📊 批量获取K线数据...")
    codes_bao = all_df['code'].tolist()
    kline_dict = {}
    if codes_bao:
        # 分批获取K线数据
        batch_size = 500
        total_batches = (len(codes_bao) + batch_size - 1) // batch_size
        
        for i in range(0, len(codes_bao), batch_size):
            batch_codes = codes_bao[i:i+batch_size]
            batch_num = i // batch_size + 1
            
            codes_str = ','.join([f"'{c}'" for c in batch_codes])
            kline_query = f"""
                SELECT code, [date], high, low, [close], volume, ma5, ma10, ma20, ma30, ma60, ma120,
                       LAG(volume) OVER (PARTITION BY code ORDER BY [date]) AS prev_volume
                FROM kline_daily
                WHERE code IN ({codes_str}) AND [date] BETWEEN DATEADD(DAY, -30, '{signal_date_str}') AND '{signal_date_str}'
            """
            
            logger.info(f"  批次 {batch_num}/{total_batches}: 获取 {len(batch_codes)} 只股票的K线...")
            query_start = time.time()
            kline_df = read_sql(kline_query, engine)
            query_time = time.time() - query_start
            
            # 只保留信号日当天的行
            kline_df = kline_df[kline_df['date'] == signal_date_str]
            
            for code, grp in kline_df.groupby('code'):
                if not grp.empty:
                    kline_dict[code] = grp.iloc[0]  # 存为 Series，方便取值
            
            logger.info(f"    获取到 {len(kline_df)} 条K线数据 (耗时 {query_time:.2f}秒)")
    
    logger.info(f"K线数据获取完成，共 {len(kline_dict)} 只股票")
    
    # ---------- 1. 输出指数底背离强度排名（含详细加减分） ----------
    logger.info("📊 开始计算指数得分...")
    index_results = []
    if not index_df.empty:
        for idx, (_, row) in enumerate(index_df.iterrows()):
            if idx % 50 == 0:
                logger.info(f"  处理指数 {idx+1}/{len(index_df)}...")
            
            detail = compute_detail_scores(row, kline_dict)
            total = detail['总分']
            base_score = row.get('total_score_core', 0) or 0
            if total < MIN_SORT_SCORE or base_score < MIN_SORT_SCORE:
                continue
            index_results.append({
                '代码': row['code'],
                '名称': row.get('code_name', ''),
                '现价': row['curr_price'],
                **detail
            })
        
        logger.info(f"指数得分计算完成，{len(index_results)} 只指数通过分数筛选")
        
        if index_results:
            sorted_index = sorted(index_results, key=lambda x: x['总分'], reverse=True)
            print("\n📊 指数底背离强度排名（详细）")
            header = (f"{'排位':<4} {'代码':<12} {'名称':<10} {'现价':<8} "
                      f"{'基础分':<6} {'加权总分':<8} {'共振':<6} {'DIF逆转':<8} "
                      f"{'1区过快':<8} {'2区过快':<8} {'反弹扣':<8} {'120回撤':<8} {'60回撤':<8} {'5日加分':<8}")
            print(header)
            print("-" * 125)
            for i, r in enumerate(sorted_index[:15], 1):
                print(f"{i:<4} {r['代码']:<12} {r['名称']:<8} {r['现价']:<8.2f} "
                      f"{r['基础分']:<6} {r['总分']:<8.0f} {r['共振加分']:<6} "
                      f"{r['背离幅度']:<8} {r['DIF逆转扣分']:<8} {r['第一区间过快扣分']:<8} {r['第二区间过快扣分']:<8} "
                      f"{r['反弹扣分']:<8} {r['120线回撤扣分']:<8} {r['60线回撤扣分']:<8} {r['5日线得分']:<10}")
            print("=" * 125)

    # ---------- 2. 个股批量硬过滤 ----------
    logger.info("")
    logger.info("🔄 开始个股硬过滤...")
    stock_df = batch_check_filters(stock_df, signal_date_str, engine)
    print(f"\n个股有效信号（通过硬过滤）: {len(stock_df)} 条")

    # ---------- 3. 个股打分 ----------
    logger.info("📊 开始计算个股得分...")
    results = []
    if not stock_df.empty:
        for idx, (_, row) in enumerate(stock_df.iterrows()):
            if idx % 200 == 0:
                logger.info(f"  处理个股 {idx+1}/{len(stock_df)}...")
            
            detail = compute_detail_scores(row, kline_dict)
            total = detail['总分']
            base_score = row.get('total_score_core', 0) or 0
            if total < MIN_SORT_SCORE or base_score < MIN_SORT_SCORE:
                continue
            results.append({
                '代码': row['code'],
                '名称': row.get('code_name', ''),
                '现价': row['curr_price'],
                **detail
            })
        
        logger.info(f"个股得分计算完成，{len(results)} 只股票通过分数筛选")

    if results:
        sorted_results = sorted(results, key=lambda x: x['总分'], reverse=True)
        print("\n📈 个股买入候选（详细）")
        header = (f"{'排位':<4} {'代码':<12} {'名称':<8} {'现价':<8} "
                  f"{'基础分':<6} {'加权总分':<8} {'共振':<6} {'背离幅度':<8} "
                  f"{'DIF逆转':<8} {'1区过快':<8} {'2区过快':<8} "
                  f"{'反弹扣':<8} {'120回撤':<8} {'60回撤':<8} {'5日线得分':<10}")
        print(header)
        print("-" * 125)
        for i, r in enumerate(sorted_results[:25], 1):
                print(f"{i:<4} {r['代码']:<12} {r['名称']:<8} {r['现价']:<8.2f} "
                  f"{r['基础分']:<6} {r['总分']:<8.0f} {r['共振加分']:<6} "
                  f"{r['背离幅度']:<8} {r['DIF逆转扣分']:<8} {r['第一区间过快扣分']:<8} {r['第二区间过快扣分']:<8} "
                  f"{r['反弹扣分']:<8} {r['120线回撤扣分']:<8} {r['60线回撤扣分']:<8} {r['5日线得分']:<10}")
        print("=" * 125)
    else:
        print("没有符合条件的个股信号。")

    print("\n⚠️  注意事项：")
    print('1. 指数排名仅反映底背离强度，不经过个股硬过滤，仅供参考。')
    print('2. 个股列表已模拟"首次站上5日线"、"被动站上"、"多头偏离"、"顶背离冷却期"等硬过滤。')
    print("3. 高开≥3%不买需在明日开盘时实时判断，脚本无法模拟。")

    # ---------- 保存指数排名到 CSV ----------
    if index_results:
        sorted_index = sorted(index_results, key=lambda x: x['总分'], reverse=True)
        with open(index_file, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.DictWriter(f, fieldnames=sorted_index[0].keys())
            writer.writeheader()
            writer.writerows(sorted_index)
        print(f"✅ 指数排名已保存至: {index_file}")
    
    # ---------- 保存个股排名到 CSV ----------
    if results:
        sorted_results = sorted(results, key=lambda x: x['总分'], reverse=True)
        with open(stock_file, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.DictWriter(f, fieldnames=sorted_results[0].keys())
            writer.writeheader()
            writer.writerows(sorted_results)
        print(f"✅ 个股推荐已保存至: {stock_file}")
    
    logger.info("=== 程序完成 ===")

if __name__ == '__main__':
    main()