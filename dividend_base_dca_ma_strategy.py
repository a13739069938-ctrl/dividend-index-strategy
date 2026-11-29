# -*- coding: utf-8 -*-
"""
底仓 + 定投 + 均线波段 —— 完整策略（红利低波 H30269）
================================================================
资金结构：
  底仓 30%：一次性买入，永不动，长期吃息
  核心定投 40%：每周定投，直到总仓位达到 70%
  战术仓 30%：跌破 MA60 或 MA120（新跌破）时买入，涨 10% 卖出
规则：
  ① 初始建底仓 30%
  ② 每周定投，累计投入达到初始资金 40% 后停止（总仓位约 70%）
  ③ 收盘新跌破 MA60 或 MA120，且当前无战术仓 → 买入 30% 战术仓
  ④ 战术仓相对成本 +10% → 全部卖出
  ⑤ 底仓/核心仓不卖
================================================================
"""
import akshare as ak
import numpy as np
import pandas as pd

INIT = 1_000_000.0
BASE, CORE_T, TAC = 0.30, 0.70, 0.30
WEEKLY, GAIN, DIV = 10_000.0, 0.10, 0.045
MAF, MAS = 60, 120


def load():
    df = ak.stock_zh_index_hist_csindex(symbol='H30269', start_date='20050101',
                                        end_date='20261127')
    df['日期'] = pd.to_datetime(df['日期'])
    df = df.drop_duplicates('日期').sort_values('日期').set_index('日期')
    return df.index, df['收盘'].astype(float).values


def run(dates, close):
    ma60 = pd.Series(close).rolling(MAF).mean().values
    ma120 = pd.Series(close).rolling(MAS).mean().values
    cash = INIT
    sb = BASE * INIT / close[0]
    cash -= BASE * INIT
    sc = st = 0.0
    core_inv = 0.0
    tac_cost = tac_buy_i = None
    trades, holds, eq = [], [], []

    for i in range(len(close)):
        p = close[i]
        cash += (sb + sc + st) * p * DIV / 252          # 分红
        # ④ 战术仓 +10% 卖出
        if st > 0 and tac_cost and p >= tac_cost * (1 + GAIN):
            cash += st * p
            trades.append(('SELL', dates[i], p))
            holds.append(i - tac_buy_i)
            st, tac_cost, tac_buy_i = 0.0, None, None
        # ③ 新跌破 MA60/MA120 买战术仓
        if st == 0 and i >= 1 and not np.isnan(ma60[i]) and not np.isnan(ma120[i]):
            c60 = close[i - 1] >= ma60[i - 1] and p < ma60[i]
            c120 = close[i - 1] >= ma120[i - 1] and p < ma120[i]
            if c60 or c120:
                amt = min(TAC * INIT, cash)
                if amt > 1000:
                    st, tac_cost, tac_buy_i = amt / p, p, i
                    cash -= amt
                    trades.append(('BUY', dates[i], p))
        # ② 每周定投
        if i % 5 == 0 and core_inv < (CORE_T - BASE) * INIT:
            amt = min(WEEKLY, (CORE_T - BASE) * INIT - core_inv, cash)
            if amt > 0:
                sc += amt / p
                core_inv += amt
                cash -= amt
        eq.append(cash + (sb + sc + st) * p)

    state = dict(sb=sb, sc=sc, st=st, cash=cash, tac_cost=tac_cost,
                 ma60=ma60[-1], ma120=ma120[-1])
    return pd.Series(eq, index=dates), trades, holds, state


def main():
    dates, close = load()
    eq, trades, holds, state = run(dates, close)
    yrs = (dates[-1] - dates[0]).days / 365.25
    total = eq.iloc[-1] / INIT - 1
    cagr = (1 + total) ** (1 / yrs) - 1
    dd = (eq / eq.cummax() - 1).min()

    print(f'回测 {dates[0].date()} ~ {dates[-1].date()}  ({yrs:.1f}年)')
    print('=' * 52)
    print(f'  期末权益   : {eq.iloc[-1]:,.0f}')
    print(f'  总收益率   : {total*100:+.1f}%')
    print(f'  年化收益   : {cagr*100:+.2f}%')
    print(f'  最大回撤   : {dd*100:+.1f}%')
    buys = [t for t in trades if t[0] == 'BUY']
    sells = [t for t in trades if t[0] == 'SELL']
    print(f'  战术仓买入 : {len(buys)} 次')
    print(f'  战术仓止盈 : {len(sells)} 次（每笔 +10%）')
    if holds:
        print(f'  平均持有   : {np.mean(holds):.0f} 天，最长 {max(holds)} 天')
    print('=' * 52)

    p = close[-1]
    posv = (state['sb'] + state['sc'] + state['st']) * p
    print(f'当前 {dates[-1].date()}  收盘 {p:.0f}  MA60 {state["ma60"]:.0f}  MA120 {state["ma120"]:.0f}')
    print(f'当前仓位约 {posv / eq.iloc[-1] * 100:.1f}%')
    if state['st'] > 0:
        gain = p / state['tac_cost'] - 1
        print(f'战术仓：持有中，成本 {state["tac_cost"]:.0f}，当前浮盈 {gain*100:+.1f}%')
        print(f'下一步：涨到 {state["tac_cost"]*(1+GAIN):.0f}（+10%）卖出')
    else:
        print('战术仓：空仓')
        print(f'下一步：新跌破 MA60({state["ma60"]:.0f}) 或 MA120({state["ma120"]:.0f}) 买 30%')
    if (state['sc'] * p) < (CORE_T - BASE) * INIT:
        print(f'定投：核心仓未满，继续每周 {WEEKLY:,.0f} 元定投')
    else:
        print('定投：核心仓已满（总仓位约70%），停止新增定投')


if __name__ == '__main__':
    main()
