# -*- coding: utf-8 -*-
"""
底仓 + 定投 + 均线波段 —— 聚宽(JoinQuant) 版
================================================================
标的：红利低波ETF 512890.XSHG（2018-12上市，回测从 2019 年开始）
资金：
  底仓 30%：首次一次性买入，永不动
  核心定投 40%：每周一投 1 万，累计投满后停止（总仓位约70%）
  战术仓 30%：新跌破 MA60 或 MA120 买入，+10% 卖出
规则同本地版。
================================================================
"""


def initialize(context):
    g.etf = '512890.XSHG'
    g.base_ratio = 0.30
    g.core_target = 0.70
    g.tac_ratio = 0.30
    g.weekly = 10000
    g.gain = 0.10

    g.init_cap = context.portfolio.starting_cash
    g.core_inv = 0.0
    g.tac_active = False
    g.tac_cost = 0.0
    g.tac_shares = 0.0
    g.inited = False

    set_benchmark(g.etf)
    set_option('use_real_price', True)
    set_order_cost(OrderCost(open_tax=0, close_tax=0,
                             open_commission=0.0003, close_commission=0.0003,
                             close_today_commission=0, min_commission=5),
                   type='stock')

    run_daily(daily_check, time='14:50')
    run_weekly(weekly_dca, weekday=1, time='14:50')


def daily_check(context):
    # 首次：建底仓 30%
    if not g.inited:
        order_target_value(g.etf, context.portfolio.total_value * g.base_ratio)
        g.inited = True
        return

    closes = attribute_history(g.etf, 121, '1d', ['close'], df=False)['close']
    if len(closes) < 121:
        return
    p = closes[-1]
    ma60, ma120 = closes[-60:].mean(), closes[-120:].mean()
    pp = closes[-2]
    pma60, pma120 = closes[-61:-1].mean(), closes[-121:-1].mean()
    cross60 = pp >= pma60 and p < ma60      # 新跌破 MA60
    cross120 = pp >= pma120 and p < ma120   # 新跌破 MA120

    # 战术仓 +10% 卖出
    if g.tac_active and p >= g.tac_cost * (1 + g.gain):
        pos = context.portfolio.positions[g.etf]
        order_target_value(g.etf, max(pos.value - g.tac_shares * p, 0))
        log.info('战术仓止盈：成本 %.3f 现价 %.3f' % (g.tac_cost, p))
        g.tac_active, g.tac_shares = False, 0.0

    # 新跌破均线买战术仓
    if not g.tac_active and (cross60 or cross120):
        amt = min(context.portfolio.total_value * g.tac_ratio,
                  context.portfolio.available_cash)
        if amt > 1000:
            g.tac_shares, g.tac_cost, g.tac_active = amt / p, p, True
            order_value(g.etf, amt)
            log.info('战术仓买入：%.3f，金额 %.0f' % (p, amt))


def weekly_dca(context):
    if not g.inited:
        return
    target = (g.core_target - g.base_ratio) * g.init_cap
    if g.core_inv >= target:
        return
    amt = min(g.weekly, target - g.core_inv, context.portfolio.available_cash)
    if amt > 1000:
        order_value(g.etf, amt)
        g.core_inv += amt
