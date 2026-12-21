# fetch_financial_incremental.py
"""
财务数据增量更新脚本

功能：
1. 只检查最近N天有新K线数据的正常上市股票
2. 通过 stock_basic 筛选普通股票（type=1, status=1）
3. 使用 AkShare 同花顺接口获取财务关键指标
4. 根据数据库已有最新报告期进行增量更新
5. 接口异常自动重试，采用递增等待
6. 记录成功、空数据、失败数量

用法：
python fetch_financial_incremental.py       # 检查最近7天
python fetch_financial_incremental.py 30    # 检查最近30天
"""

import sys
import pymssql
import configparser
import os
import time
import logging

from datetime import datetime, timedelta

import akshare as ak
import pandas as pd
import numpy as np


# ============================================================
# 1. 配置区
# ============================================================

CONFIG_PATH = r"D:\projects\Baostock-data\src\config.ini"

LOG_DIR = r"D:\projects\Baostock-data\logs"

# 默认检查最近7天
CHECK_DAYS = 7

# 股票之间的请求间隔（秒）
REQUEST_INTERVAL = 1

# 接口失败重试次数（不包括首次请求）
RETRY_TIMES = 2

# 重试等待基数
RETRY_BASE_DELAY = 2

# 每多少只股票输出一次进度
PROGRESS_INTERVAL = 100


# ============================================================
# 2. 同花顺指标名称 -> 数据库字段映射
# ============================================================

THS_METRIC_TO_DB = {
    "parent_holder_net_profit": "net_profit",
    "operating_income_total": "revenue",
    "basic_eps": "eps",
    "calc_per_net_assets": "bps",
    "index_per_operating_cash_flow_net": "ocf_per_share",
    "index_weighted_avg_roe": "roe",
    "index_full_diluted_roe": "roe_diluted",
    "sale_net_interest_ratio": "sales_net_profit_ratio",
    "assets_debt_ratio": "debt_ratio",
    "current_ratio": "current_ratio",
    "quick_ratio": "quick_ratio",
    "index_deduct_holder_net_profit": "deducted_profit",
    "calculate_parent_holder_net_profit_yoy_growth_ratio": "net_profit_yoy",
    "calculate_operating_income_total_yoy_growth_ratio": "revenue_yoy",
}


# 数据库字段顺序
FIN_QUARTERLY_COLUMNS = [
    "stock_code",
    "report_date",
    "net_profit",
    "net_profit_yoy",
    "deducted_profit",
    "revenue",
    "revenue_yoy",
    "eps",
    "bps",
    "ocf_per_share",
    "roe",
    "roe_diluted",
    "sales_net_profit_ratio",
    "debt_ratio",
    "current_ratio",
    "quick_ratio",
]


# ============================================================
# 3. 日志初始化
# ============================================================

def setup_logging():

    os.makedirs(LOG_DIR, exist_ok=True)

    log_file = os.path.join(
        LOG_DIR,
        f"fetch_financial_incr_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    )

    logger = logging.getLogger()

    # 根 logger 设为 DEBUG，让文件 handler 能接住 DEBUG 级别的每只股票进度
    # 控制台 handler 仍是 INFO，所以控制台输出保持原样
    logger.setLevel(logging.DEBUG)

    if logger.handlers:
        logger.handlers.clear()

    # 文件日志
    fh = logging.FileHandler(
        log_file,
        encoding="utf-8"
    )

    fh.setLevel(logging.DEBUG)

    fh.setFormatter(
        logging.Formatter(
            "%(asctime)s [%(levelname)s] %(message)s"
        )
    )

    logger.addHandler(fh)

    # 控制台日志
    ch = logging.StreamHandler()

    ch.setLevel(logging.INFO)

    ch.setFormatter(
        logging.Formatter(
            "%(asctime)s %(message)s",
            datefmt="%H:%M:%S"
        )
    )

    logger.addHandler(ch)

    return log_file


# ============================================================
# 4. 数据库连接配置
# ============================================================

def load_db_config():

    config = configparser.ConfigParser()

    config.read(
        CONFIG_PATH,
        encoding="utf-8"
    )

    section = config["sqlserver"]

    return {
        "server": section.get("server", "localhost"),
        "database": section.get("database", "BaostockData"),
        "user": section.get("username", ""),
        "password": section.get("password", ""),
    }


# ============================================================
# 5. 获取需要检查的股票
# ============================================================

def get_stocks_to_check(conn, check_days):
    """
    获取需要检查的股票：

    1. 最近 check_days 天有新K线数据
    2. tradestatus = 1
    3. stock_basic.type = 1（普通股票）
    4. stock_basic.status = 1（正常状态）
    5. 排除数据库中已有预期最新报告期数据的股票
    """

    since = (
        datetime.now() - timedelta(days=check_days)
    ).strftime("%Y-%m-%d")

    # 计算当前预期最新报告期
    today = datetime.now().date()
    year = today.year

    if today.month <= 3:
        latest_report = datetime(year - 1, 12, 31).date()
    elif today.month <= 6:
        latest_report = datetime(year, 3, 31).date()
    elif today.month <= 9:
        latest_report = datetime(year, 6, 30).date()
    else:
        latest_report = datetime(year, 9, 30).date()

    sql = """
    SELECT DISTINCT k.code
    FROM kline_daily k

    INNER JOIN stock_basic s
        ON k.code = s.code

    WHERE k.[date] >= %s
      AND k.tradestatus = 1
      AND s.type = 1
      AND s.status = 1
      AND NOT EXISTS (
          SELECT 1
          FROM fin_quarterly f
          WHERE f.stock_code = k.code
            AND f.report_date >= %s
      )

    ORDER BY k.code
    """

    cursor = conn.cursor()

    cursor.execute(sql, (since, latest_report))

    stocks = [
        row[0] for row in cursor.fetchall()
    ]

    cursor.close()

    logging.info(
        f"股票筛选完成：最近{check_days}天，"
        f"预期最新报告期 {latest_report}，"
        f"符合条件的普通股票 {len(stocks)} 只"
    )

    return stocks


# ============================================================
# 6. BaoStock代码转换为AkShare代码
# ============================================================

def stock_code_to_aksymbol(db_code):
    """
    BaoStock格式：
        sh.600000 -> 600000
        sz.000001 -> 000001

    同花顺接口使用六位股票代码。
    """

    if not db_code:
        raise ValueError("股票代码为空")

    return str(db_code).split(".")[-1]


# ============================================================
# 7. 获取单只股票财务数据
# ============================================================

def fetch_one_stock(aksymbol):
    """
    拉取单只股票财务数据。

    返回：
        (DataFrame, "success")   成功
        (None, "empty")          空数据或股票无对应财务数据
        (None, "failed")         接口最终失败
    """

    for attempt in range(RETRY_TIMES + 1):

        try:

            df = ak.stock_financial_key_indicator_ths(
                symbol=aksymbol,
                indicator="按报告期"
            )

            # 空数据检查
            if df is None or df.empty:

                logging.warning(
                    f"{aksymbol} 接口返回空数据"
                )

                return None, "empty"

            # 检查必要字段
            required_columns = [
                "report_date",
                "metric_name",
                "value"
            ]

            missing_columns = [
                c for c in required_columns
                if c not in df.columns
            ]

            if missing_columns:

                logging.error(
                    f"{aksymbol} 接口返回字段异常，"
                    f"缺少字段: {missing_columns}，"
                    f"实际字段: {df.columns.tolist()}"
                )

                return None, "failed"

            # 检查目标指标
            available_metrics = set(
                df["metric_name"].dropna().unique()
            )

            needed = [
                m for m in THS_METRIC_TO_DB
                if m in available_metrics
            ]

            if not needed:

                logging.warning(
                    f"{aksymbol} 未找到目标财务指标"
                )

                return None, "empty"

            # 提取需要的指标
            sub = df[
                df["metric_name"].isin(needed)
            ].copy()

            # 转换为宽表
            wide = sub.pivot_table(
                index="report_date",
                columns="metric_name",
                values="value",
                aggfunc="first"
            ).reset_index()

            # 指标字段映射
            rename_map = {
                k: v
                for k, v in THS_METRIC_TO_DB.items()
                if k in wide.columns
            }

            wide = wide.rename(
                columns=rename_map
            )

            # 日期转换
            wide["report_date"] = pd.to_datetime(
                wide["report_date"],
                errors="coerce"
            ).dt.date

            wide = wide.dropna(
                subset=["report_date"]
            )

            if wide.empty:

                logging.warning(
                    f"{aksymbol} 透视后无有效数据"
                )

                return None, "empty"

            # 补齐数据库字段
            for c in FIN_QUARTERLY_COLUMNS:

                if c not in wide.columns:
                    wide[c] = None

            # 去掉stock_code，入库时单独填充
            data_cols = [
                c for c in FIN_QUARTERLY_COLUMNS
                if c != "stock_code"
            ]

            wide = wide[data_cols]

            wide = wide.sort_values(
                "report_date",
                ascending=False
            )

            return wide, "success"

        except KeyError as e:

            # AkShare内部解析不到data字段。
            # 常见原因是同花顺返回code not exist等错误JSON。
            # 不对这种错误立即重复请求。

            if e.args == ("data",):

                logging.warning(
                    f"{aksymbol} 同花顺未返回data字段，"
                    f"可能是代码不被接口识别或无财务数据，跳过"
                )

                return None, "empty"

            logging.exception(
                f"{aksymbol} 数据字段异常"
            )

            return None, "failed"

        except Exception as e:

            logging.warning(
                f"拉取 {aksymbol} 失败 "
                f"(attempt {attempt + 1}/{RETRY_TIMES + 1}): "
                f"{repr(e)}"
            )

            if attempt < RETRY_TIMES:

                delay = RETRY_BASE_DELAY * (2 ** attempt)

                logging.info(
                    f"{aksymbol} 等待 {delay} 秒后重试"
                )

                time.sleep(delay)

            else:

                logging.exception(
                    f"{aksymbol} 最终拉取失败"
                )

                return None, "failed"

    return None, "failed"


# ============================================================
# 8. 获取数据库已有最新报告期
# ============================================================

def get_existing_latest_date(conn, stock_code):
    """
    查询数据库中该股票最新报告期。
    """

    sql = """
    SELECT MAX(report_date)
    FROM fin_quarterly
    WHERE stock_code = %s
    """

    cursor = conn.cursor()

    cursor.execute(
        sql,
        (stock_code,)
    )

    row = cursor.fetchone()

    cursor.close()

    return row[0] if row and row[0] else None


# ============================================================
# 9. 保存新增财务记录
# ============================================================

def save_new_records(conn, stock_code, df, existing_latest):
    """
    只插入比数据库最新报告期更新的数据。

    注意：
    本版本保持原有逻辑，不更新已经存在的报告期。
    """

    if df is None or df.empty:
        return 0

    before = len(df)

    # 只保留最新报告期之后的数据
    if existing_latest:

        df = df[
            df["report_date"] > existing_latest
        ]

    after = len(df)

    logging.debug(
        f"{stock_code} 过滤前{before}条，"
        f"过滤后{after}条，"
        f"existing_latest={existing_latest}"
    )

    if df.empty:
        return 0

    cursor = conn.cursor()

    inserted = 0

    placeholders = ", ".join(
        ["%s"] * len(FIN_QUARTERLY_COLUMNS)
    )

    sql = f"""
    INSERT INTO fin_quarterly
    ({', '.join(FIN_QUARTERLY_COLUMNS)})
    VALUES ({placeholders})
    """

    try:

        for _, row in df.iterrows():

            if pd.isna(row.get("report_date")):
                continue

            vals = []

            for c in FIN_QUARTERLY_COLUMNS:

                if c == "stock_code":

                    vals.append(stock_code)

                elif c == "report_date":

                    vals.append(row.get("report_date"))

                else:

                    v = row.get(c)

                    if v is None or pd.isna(v):

                        vals.append(None)

                    else:

                        try:
                            vals.append(float(v))
                        except (ValueError, TypeError):
                            vals.append(None)

            cursor.execute(
                sql,
                tuple(vals)
            )

            inserted += 1

        conn.commit()

    except Exception as e:

        conn.rollback()

        logging.exception(
            f"{stock_code} 入库失败，已回滚本股票本次事务: {e}"
        )

        inserted = 0

    finally:

        cursor.close()

    return inserted


# ============================================================
# 10. 主程序
# ============================================================

def main():

    # 获取检查天数
    try:

        check_days = (
            int(sys.argv[1])
            if len(sys.argv) > 1
            else CHECK_DAYS
        )

        if check_days <= 0:
            raise ValueError("检查天数必须大于0")

    except ValueError as e:

        print(f"参数错误: {e}")
        return

    # 初始化日志
    log_file = setup_logging()

    logging.info("=" * 60)

    logging.info(
        f"财务数据增量更新启动"
    )

    logging.info(
        f"检查最近 {check_days} 天"
    )

    logging.info(
        f"AkShare版本: {ak.__version__}"
    )

    logging.info(
        f"日志文件: {log_file}"
    )

    logging.info("=" * 60)

    conn = None

    try:

        # 连接数据库
        db_config = load_db_config()

        conn = pymssql.connect(
            **db_config
        )

        logging.info(
            f"数据库连接成功: {db_config['database']}"
        )

        # 获取股票列表
        stocks = get_stocks_to_check(
            conn,
            check_days
        )

        total = len(stocks)

        logging.info(
            f"待检查股票: {total} 只"
        )

        # 统计数据
        updated = 0
        new_records = 0

        fetch_failed = 0
        fetch_empty = 0

        no_new_data = 0

        start_time = time.time()

        # 逐只股票处理
        for i, stock in enumerate(stocks, 1):
            time.sleep(REQUEST_INTERVAL)  # 请求间隔
            # 每只股票一行进度，仅写入文件日志（DEBUG 级别，控制台 INFO 不显示）
            logging.debug(
                f"[{i}/{total}] 开始处理 {stock}"
            )

            status = "unknown"
            n = 0

            try:

                # BaoStock代码转换
                aksymbol = stock_code_to_aksymbol(
                    stock
                )

                # 查询数据库最新报告期
                existing = get_existing_latest_date(
                    conn,
                    stock
                )

                # 获取财务数据
                df, fetch_status = fetch_one_stock(
                    aksymbol
                )

                if fetch_status == "failed":

                    fetch_failed += 1
                    status = "failed"

                elif fetch_status == "empty":

                    fetch_empty += 1
                    status = "empty"

                else:

                    # 保存新增记录
                    n = save_new_records(
                        conn,
                        stock,
                        df,
                        existing
                    )

                    if n > 0:

                        updated += 1
                        new_records += n
                        status = f"updated(+{n})"

                        logging.info(
                            f"[{i}/{total}] {stock} "
                            f"新增 {n} 条财务记录"
                        )

                    else:

                        no_new_data += 1
                        status = "no_new"

            except Exception as e:

                fetch_failed += 1
                status = "exception"

                logging.exception(
                    f"{stock} 处理异常: {e}"
                )

            # 每只股票的结果行，仅写入文件日志
            logging.debug(
                f"[{i}/{total}] {stock} -> {status}"
            )

            # 定期输出进度
            if i % PROGRESS_INTERVAL == 0:

                elapsed = time.time() - start_time

                logging.info(
                    f"进度 [{i}/{total}] "
                    f"更新股票 {updated} 只, "
                    f"新增记录 {new_records} 条, "
                    f"无新数据 {no_new_data} 只, "
                    f"空数据 {fetch_empty} 只, "
                    f"失败 {fetch_failed} 只, "
                    f"耗时 {elapsed / 60:.1f} 分钟"
                )

            # 请求间隔
            time.sleep(REQUEST_INTERVAL)

        # 最终统计
        elapsed = time.time() - start_time

        logging.info("=" * 60)

        logging.info("财务数据增量更新完成")

        logging.info(
            f"检查股票: {total} 只"
        )

        logging.info(
            f"成功更新: {updated} 只"
        )

        logging.info(
            f"新增财务记录: {new_records} 条"
        )

        logging.info(
            f"无新报告期: {no_new_data} 只"
        )

        logging.info(
            f"空数据/不支持: {fetch_empty} 只"
        )

        logging.info(
            f"接口或处理失败: {fetch_failed} 只"
        )

        logging.info(
            f"总耗时: {elapsed / 60:.2f} 分钟"
        )

        logging.info("=" * 60)

    except Exception as e:

        logging.exception(
            f"主程序执行异常: {e}"
        )

    finally:

        if conn is not None:
            conn.close()

            logging.info(
                "数据库连接已关闭"
            )


# ============================================================
# 11. 程序入口
# ============================================================

if __name__ == "__main__":

    main()