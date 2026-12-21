# scripts/download_industry_data.py
# -*- coding: utf-8 -*-
"""
板块历史数据 —— 免费公开接口取数脚本（东方财富公开行情接口）
=========================================================
解决：Choice 终端「板块监控」画面只有当日截面，无法回测的问题。
思路：用东财公开的接口，拿到板块指数历史 + 成分股历史，
      自行聚合出 涨跌家数 / 涨停家数 等截面字段，落库后即可回测。

接口一览（均无需 key、无需注册）
  1) 板块日K线   https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=90.BK1222
  2) 板块成分股  https://push2.eastmoney.com/api/qt/clist/get?fs=b:BK1222

用法：
  python download_industry_data.py --board BK1222 --start 20200101 --out BK1222.csv
  python download_industry_data.py --board BK1222 --start 20200101 --out BK1222.csv --no-aggregate

成分股列表会缓存到同目录的 stocks_BK1222.json，下次运行直接读缓存，
避免每次都请求 clist 接口（该接口限流很紧）。想强制刷新加 --refresh-stocks。

依赖：仅 curl（系统自带）+ Python 标准库，无需 pip install。
"""
import argparse, csv, json, os, subprocess, sys, time
from collections import defaultdict

UT = "bd1d9ddb04089700cf9c27f6f7426281"   # 东财公开接口的固定 token
HOST_LIST = "https://push2.eastmoney.com"      # 主域名，比 82.push2 稳
HOST_HIS = "https://push2his.eastmoney.com"

HEADERS = [
    "-H", "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "-H", "Referer: https://quote.eastmoney.com/",
]


def fetch(url, tries=5, backoff=3.0):
    """curl 取 JSON，带重试。

    关键点：
      - encoding='utf-8'：Windows 下 subprocess 默认 GBK，东财返回 UTF-8，不指定会崩
      - 带 User-Agent / Referer：降低被风控概率
      - backoff 线性递增：clist 接口被限流时需要更长冷却
    """
    for i in range(tries):
        p = subprocess.run(
            ["curl", "-s", "-m", "25"] + HEADERS + [url],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            j = json.loads(p.stdout)
            return j
        except Exception:
            time.sleep(backoff * (i + 1))
    raise RuntimeError("请求失败：" + url[:150])


def paged(fs, fields, page_size=100):
    """分页拉取 clist 接口（翻页间隔 0.5s，避免触发限流）"""
    out, pn = [], 1
    while True:
        url = (f"{HOST_LIST}/api/qt/clist/get?pn={pn}&pz={page_size}&po=1&np=1&ut={UT}"
               f"&fltt=2&invt=2&fid=f3&fs={fs}&fields={fields}")
        d = fetch(url).get("data")
        if not d:
            break
        out += d["diff"]
        if len(out) >= d["total"]:
            break
        pn += 1
        time.sleep(0.5)
    return out


def kline(secid, beg="19900101", end="20500101"):
    """日K线：日期,开,收,高,低,成交量,成交额,振幅,涨跌幅,涨跌额,换手率"""
    url = (f"{HOST_HIS}/api/qt/stock/kline/get?secid={secid}"
           f"&ut={UT}"
           f"&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
           f"&klt=101&fqt=1&beg={beg}&end={end}")
    d = fetch(url).get("data")
    if not d or not d.get("klines"):
        return []
    return [k.split(",") for k in d["klines"]]


def secid_of(code):
    """个股代码 -> 东财 secid：0=深市, 1=沪市"""
    return ("1." if code[0] == "6" else "0.") + code


def limit_threshold(code):
    """涨停判定阈值（%）：创业板/科创板20cm，北交所30cm，其余10cm"""
    if code.startswith(("30", "68")):
        return 19.5
    if code.startswith(("8", "4")):
        return 29.5
    return 9.8


def load_stocks(bk, refresh=False):
    """拉取板块成分股，缓存到本地 stocks_{bk}.json，避免反复请求 clist"""
    cache = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"stocks_{bk}.json")
    if not refresh and os.path.exists(cache):
        with open(cache, "r", encoding="utf-8") as f:
            stocks = json.load(f)
        print(f"      读取成分股缓存 {cache}（{len(stocks)} 只）")
        return stocks
    print(f"      请求 clist 成分股列表…")
    stocks = paged(f"b:{bk}", "f12,f14")
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(stocks, f, ensure_ascii=False, indent=2)
    print(f"      已缓存到 {cache}（{len(stocks)} 只）")
    return stocks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", required=True, help="东财板块代码，如 BK1222")
    ap.add_argument("--start", default="20200101")
    ap.add_argument("--out", default="board_panel.csv")
    ap.add_argument("--no-aggregate", action="store_true", help="只导板块指数，不拉成分股（更快）")
    ap.add_argument("--refresh-stocks", action="store_true", help="强制重新拉取成分股列表（忽略缓存）")
    a = ap.parse_args()

    bk = a.board.strip()
    bname = bk  # 不再解析中文名，名称列直接复用板块代码

    print(f"[1/3] 板块指数日线：{bk}")
    idx = {k[0]: k for k in kline("90." + bk, a.start)}
    if not idx:
        raise SystemExit("该板块无历史K线")
    print(f"      {len(idx)} 个交易日，{min(idx)} ~ {max(idx)}")

    # 成分股聚合：涨跌家数 / 涨停跌停家数 / 成交额合计
    agg = defaultdict(lambda: dict(up=0, down=0, flat=0, lu=0, ld=0, amt=0.0, pct=[]))
    if not a.no_aggregate:
        stocks = load_stocks(bk, refresh=a.refresh_stocks)
        print(f"[2/3] 成分股 {len(stocks)} 只，逐只取日线…")
        for i, s in enumerate(stocks, 1):
            code = s["f12"]
            lp = limit_threshold(code)
            try:
                ks = kline(secid_of(code), a.start)
            except RuntimeError as e:
                print(f"      跳过 {code}：{e}")
                continue
            for k in ks:
                try:
                    pct = float(k[8])
                except (ValueError, IndexError):
                    continue
                d = agg[k[0]]
                d["pct"].append(pct)
                if pct > 0.001:
                    d["up"] += 1
                elif pct < -0.001:
                    d["down"] += 1
                else:
                    d["flat"] += 1
                if pct >= lp:
                    d["lu"] += 1
                if pct <= -lp:
                    d["ld"] += 1
                try:
                    d["amt"] += float(k[6])
                except (ValueError, IndexError):
                    pass
            if i % 20 == 0:
                print(f"      {i}/{len(stocks)}")
            time.sleep(0.2)

    # 组装面板
    dates = sorted(idx)
    close = [float(idx[d][2]) for d in dates]

    def ret(n, i):
        return round((close[i] / close[i - n] - 1) * 100, 2) if i - n >= 0 else ""

    ytd_start = {}
    for i, d in enumerate(dates):
        ytd_start.setdefault(d[:4], i)

    rows = []
    for i, d in enumerate(dates):
        k = idx[d]
        g = agg.get(d, {})
        n = len(g.get("pct", [])) or 1
        rows.append({
            "日期": d,
            "板块代码": bk,
            "板块名称": bname,
            "收盘": float(k[2]),
            "涨跌幅%": float(k[8]),
            "成交额(亿)": round(float(k[6]) / 1e8, 2),
            "换手率%": float(k[10]),
            "振幅%": float(k[7]),
            "上涨家数": g.get("up", ""),
            "下跌家数": g.get("down", ""),
            "平盘家数": g.get("flat", ""),
            "涨停家数": g.get("lu", ""),
            "跌停家数": g.get("ld", ""),
            "成分等权涨跌幅%": round(sum(g.get("pct", [0])) / n, 2) if g else "",
            "覆盖成分数": n if g else "",
            "5日涨幅%": ret(5, i),
            "10日涨幅%": ret(10, i),
            "20日涨幅%": ret(20, i),
            "60日涨幅%": ret(60, i),
            "120日涨幅%": ret(120, i),
            "250日涨幅%": ret(250, i),
            "年初至今%": round((close[i] / close[ytd_start[d[:4]] - 1] - 1) * 100, 2) if ytd_start[d[:4]] > 0 else "",
        })

    print(f"[3/3] 写出 {len(rows)} 行 -> {a.out}")
    with open(a.out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()