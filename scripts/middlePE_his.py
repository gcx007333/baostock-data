# scripts\middlePE_his.py
import akshare as ak
import pandas as pd
import matplotlib.pyplot as plt

# 1. 获取全A股估值历史数据（TTM和LYR）
df = ak.stock_a_ttm_lyr()

# 2. 数据预览
print("数据前5行：")
print(df.head())
print("\n数据后5行：")
print(df.tail())

# 3. 数据处理
df['date'] = pd.to_datetime(df['date'])          # 日期列转为datetime
df = df.sort_values('date')                       # 按日期升序排列

# 4. 提取用于绘图的列：这里以 TTM 中位数为例
dates = df['date']
pe_mid_ttm = df['middlePETTM']                     # 滚动市盈率(TTM)中位数

# 你也可以换成静态市盈率中位数：pe_mid_lyr = df['middlePELYR']

# 5. 绘制走势图
plt.figure(figsize=(14, 6))
plt.plot(dates, pe_mid_ttm, color='darkgreen', linewidth=1.5, label='全A TTM市盈率中位数')
plt.xlabel('日期')
plt.ylabel('市盈率 (倍)')
plt.title('A股近20年滚动市盈率(TTM)中位数走势')
plt.legend()
plt.grid(True, linestyle='--', alpha=0.6)
plt.tight_layout()
plt.show()

# 6. 输出统计信息
print("\n===== 统计信息 (TTM中位数) =====")
print(f"数据期间：{dates.min().date()} 至 {dates.max().date()}")
print(f"中位数的中位数：{pe_mid_ttm.median():.2f} 倍")
print(f"中位数的平均值：{pe_mid_ttm.mean():.2f} 倍")
print(f"历史最低值：{pe_mid_ttm.min():.2f} 倍 (日期：{dates[pe_mid_ttm.idxmin()].date()})")
print(f"历史最高值：{pe_mid_ttm.max():.2f} 倍 (日期：{dates[pe_mid_ttm.idxmax()].date()})")

# 7. 可选：查看当前值及历史分位（接口已直接提供）
latest = df.iloc[-1]
print("\n===== 最新估值状态 =====")
print(f"最新日期：{latest['date'].date()}")
print(f"TTM中位数：{latest['middlePETTM']:.2f} 倍")
print(f"在全部历史中的分位数：{latest['quantileInAllHistoryMiddlePeTtm']:.2%}")
print(f"在最近10年中的分位数：{latest['quantileInRecent10YearsMiddlePeTtm']:.2%}")