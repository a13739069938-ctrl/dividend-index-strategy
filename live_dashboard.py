# -*- coding: utf-8 -*-
"""
512890 红利低波 · 实时策略看板（实盘模拟，从 0 开始）
运行：python live_dashboard.py   → 浏览器打开 http://localhost:8123
特性：腾讯实时行情、MA60/MA120、底仓/定投/战术仓信号、模拟持仓与交易记录
"""
import json
import os
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import akshare as ak
import pandas as pd

STATE_FILE = 'live_state.json'
START_CAP = 1_000_000.0
BASE, CORE_T, TAC = 0.30, 0.70, 0.30
WEEKLY, GAIN = 10_000.0, 0.10
_cache = {'ts': 0.0, 'closes': None}


def fetch_quote():
    """腾讯实时行情"""
    req = urllib.request.Request('https://qt.gtimg.cn/q=sh512890',
                                 headers={'User-Agent': 'Mozilla/5.0'})
    txt = urllib.request.urlopen(req, timeout=8).read().decode('gbk', 'ignore')
    f = txt.split('"')[1].split('~')
    def num(i, d=0.0):
        try:
            return float(f[i])
        except Exception:
            return d
    return {'name': f[1], 'price': num(3), 'prev': num(4), 'open': num(5),
            'time': f[30] if len(f) > 30 else '', 'change': num(31), 'pct': num(32),
            'high': num(33), 'low': num(34)}


def get_closes():
    if _cache['closes'] is not None and datetime.now().timestamp() - _cache['ts'] < 300:
        return _cache['closes']
    df = ak.fund_etf_hist_sina(symbol='sh512890')
    df['date'] = pd.to_datetime(df['date'])
    df = df.drop_duplicates('date').sort_values('date')
    closes = df.set_index('date')['close'].astype(float)
    _cache.update(ts=datetime.now().timestamp(), closes=closes)
    return closes


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding='utf-8') as f:
            return json.load(f)
    return {'start': datetime.now().strftime('%Y-%m-%d'), 'cash': START_CAP,
            'shares': 0.0, 'avg_cost': 0.0, 'base_done': False,
            'core_inv': 0.0, 'tac_shares': 0.0, 'tac_cost': 0.0,
            'last_dca': '', 'trades': []}


def save_state(s):
    with open(STATE_FILE, 'w', encoding='utf-8') as f:
        json.dump(s, f, ensure_ascii=False, indent=2)


def build_state():
    q = fetch_quote()
    price = q['price'] or q['prev']
    closes = get_closes()
    today = pd.Timestamp(datetime.now().date())
    now = datetime.now()
    trading = now.weekday() < 5 and (9 <= now.hour < 16)
    series = closes.copy()
    if closes.index[-1] < today and trading:
        series = pd.concat([closes, pd.Series([price], index=[today])])
    elif closes.index[-1].date() == today and trading:
        series.iloc[-1] = price
    ma60 = series.iloc[-60:].mean()
    ma120 = series.iloc[-120:].mean()
    prev_close = series.iloc[-2]
    prev_ma60 = series.iloc[-61:-1].mean()
    prev_ma120 = series.iloc[-121:-1].mean()
    cross60 = prev_close >= prev_ma60 and price < ma60
    cross120 = prev_close >= prev_ma120 and price < ma120

    s = load_state()
    total = s['cash'] + s['shares'] * price
    pos_pct = s['shares'] * price / total * 100 if total else 0
    gain = price / s['avg_cost'] - 1 if s['avg_cost'] else 0
    tac_gain = price / s['tac_cost'] - 1 if s['tac_cost'] else 0

    week = datetime.now().strftime('%G-W%V')
    dca_due = s['base_done'] and s['core_inv'] < (CORE_T - BASE) * START_CAP \
        and s['last_dca'] != week

    if not s['base_done']:
        signal, level = '建议建底仓 30%', 'base'
    elif s['tac_shares'] > 0 and tac_gain >= GAIN:
        signal, level = f'战术仓 +{tac_gain*100:.1f}%，建议卖出', 'sell'
    elif s['tac_shares'] == 0 and (cross60 or cross120):
        signal, level = '跌破 MA60/MA120，建议买战术仓 30%', 'buy'
    elif dca_due:
        signal, level = '本周定投 1 万', 'dca'
    else:
        signal, level = '持有等待', 'hold'

    return {'quote': q, 'price': price, 'ma60': float(ma60), 'ma120': float(ma120),
            'cross60': bool(cross60), 'cross120': bool(cross120),
            'portfolio': {'cash': s['cash'], 'shares': s['shares'], 'total': total,
                          'pos_pct': pos_pct, 'gain': gain, 'tac_gain': tac_gain,
                          'base_done': s['base_done'], 'core_inv': s['core_inv'],
                          'tac_shares': s['tac_shares'], 'tac_cost': s['tac_cost'],
                          'start': s['start']},
            'signal': signal, 'level': level, 'trades': s['trades'][-20:],
            'server_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S')}


def do_trade(action):
    s = load_state()
    price = fetch_quote()['price']
    total = s['cash'] + s['shares'] * price
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    if action == 'reset':
        s = {'start': datetime.now().strftime('%Y-%m-%d'), 'cash': START_CAP,
             'shares': 0.0, 'avg_cost': 0.0, 'base_done': False,
             'core_inv': 0.0, 'tac_shares': 0.0, 'tac_cost': 0.0,
             'last_dca': '', 'trades': []}
        save_state(s)
        return {'ok': True, 'msg': '已重置'}

    if action == 'base' and not s['base_done']:
        amt = min(total * BASE, s['cash'])
    elif action == 'dca':
        amt = min(WEEKLY, max((CORE_T - BASE) * START_CAP - s['core_inv'], 0), s['cash'])
    elif action == 'tac_buy' and s['tac_shares'] == 0:
        amt = min(total * TAC, s['cash'])
    elif action == 'tac_sell' and s['tac_shares'] > 0:
        amt = s['tac_shares'] * price
    else:
        return {'ok': False, 'msg': '当前不允许该操作'}

    if amt <= 0:
        return {'ok': False, 'msg': '资金不足或仓位为0'}

    if action == 'tac_sell':
        sell = s['tac_shares']
        s['shares'] -= sell
        s['cash'] += amt
        s['tac_shares'] = 0.0
        s['tac_cost'] = 0.0
        if s['shares'] < 1e-9:
            s['shares'] = 0.0
            s['avg_cost'] = 0.0
    else:
        shares = amt / price
        s['avg_cost'] = (s['avg_cost'] * s['shares'] + amt) / (s['shares'] + shares)
        s['shares'] += shares
        s['cash'] -= amt
        if action == 'base':
            s['base_done'] = True
        elif action == 'dca':
            s['core_inv'] += amt
            s['last_dca'] = datetime.now().strftime('%G-W%V')
        elif action == 'tac_buy':
            s['tac_shares'] = shares
            s['tac_cost'] = price

    s['trades'].append({'time': now, 'action': action, 'price': price,
                        'amount': abs(amt)})
    save_state(s)
    return {'ok': True, 'msg': '已记录'}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body.encode('utf-8'))

    def do_GET(self):
        if self.path == '/' or self.path.startswith('/index'):
            self._send(200, HTML, 'text/html; charset=utf-8')
        elif self.path.startswith('/api/state'):
            try:
                self._send(200, json.dumps(build_state(), ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({'error': str(e)}, ensure_ascii=False))
        else:
            self._send(404, 'not found')

    def do_POST(self):
        if self.path.startswith('/api/trade'):
            n = int(self.headers.get('Content-Length', 0))
            body = json.loads(self.rfile.read(n) or b'{}')
            self._send(200, json.dumps(do_trade(body.get('action', '')), ensure_ascii=False))
        else:
            self._send(404, 'not found')


HTML = r'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>512890 实时策略看板</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{background:#0b1220;color:#e6edf7;font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;padding:24px 16px 50px}
.wrap{max-width:1000px;margin:0 auto}
.head{display:flex;justify-content:space-between;align-items:flex-end;flex-wrap:wrap;gap:10px}
h1{font-size:20px}.sub{color:#7d8ba3;font-size:12px;margin-top:4px}
.live{color:#4ade80;font-size:12px}.live i{display:inline-block;width:8px;height:8px;border-radius:50%;background:#4ade80;margin-right:5px;animation:p 1.2s infinite}
@keyframes p{50%{opacity:.25}}
.price{font-size:44px;font-weight:700;margin:14px 0 2px}
.chg{font-size:14px;margin-left:8px}
.up{color:#ef4444}.down{color:#22c55e}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:16px 0}
.card{background:#121c2e;border:1px solid #1f2b40;border-radius:11px;padding:14px}
.card .k{color:#7d8ba3;font-size:11px;margin-bottom:6px}
.card .v{font-size:16px;font-weight:600}
.signal{border-radius:11px;padding:16px;margin:14px 0;font-size:17px;font-weight:600;border:1px solid}
.signal.base{background:#1a2740;border-color:#2f4a7a;color:#8ab4ff}
.signal.buy{background:#1d3a2a;border-color:#2f6a48;color:#4ade80}
.signal.sell{background:#3a2a1d;border-color:#7a5a2f;color:#f0b429}
.signal.dca{background:#1a2f40;border-color:#2f6a7a;color:#67e8f9}
.signal.hold{background:#161f2f;border-color:#26334a;color:#9aa8bf}
.btns{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}
button{background:#1c2940;color:#dbe6f7;border:1px solid #2b3d5c;border-radius:8px;padding:10px 16px;font-size:13px;cursor:pointer}
button:hover{background:#25395a}
button.warn{background:#2a1d1d;border-color:#5c2b2b;color:#f0a0a0}
table{width:100%;border-collapse:collapse;font-size:13px;margin-top:8px}
th{text-align:left;color:#7d8ba3;font-weight:500;padding:7px 6px;border-bottom:1px solid #1f2b40}
td{padding:8px 6px;border-bottom:1px solid #16202f}
.panel{background:#121c2e;border:1px solid #1f2b40;border-radius:11px;padding:16px;margin-top:14px}
.panel h2{font-size:14px;margin-bottom:8px;color:#cdd8ea}
@media(max-width:720px){.grid{grid-template-columns:repeat(2,1fr)}.price{font-size:34px}}
</style></head><body><div class="wrap">
<div class="head"><div><h1>512890 红利低波 · 实时策略看板</h1>
<div class="sub" id="start"></div></div><div class="live"><i></i>LIVE <span id="tm"></span></div></div>

<div><span class="price" id="px">--</span><span class="chg" id="chg"></span></div>
<div class="sub" id="ohlc"></div>

<div class="signal hold" id="sig">加载中…</div>

<div class="grid">
  <div class="card"><div class="k">MA60 / MA120</div><div class="v" id="ma">--</div></div>
  <div class="card"><div class="k">总资产</div><div class="v" id="total">--</div></div>
  <div class="card"><div class="k">仓位 / 浮盈</div><div class="v" id="pos">--</div></div>
  <div class="card"><div class="k">现金 / 持股</div><div class="v" id="cash">--</div></div>
</div>

<div class="btns">
  <button onclick="trade('base')">建底仓 30%</button>
  <button onclick="trade('dca')">定投 1 万</button>
  <button onclick="trade('tac_buy')">买战术仓 30%</button>
  <button onclick="trade('tac_sell')">卖战术仓</button>
  <button class="warn" onclick="if(confirm('确认重置为 0 仓？'))trade('reset')">重置</button>
</div>

<div class="panel"><h2>交易记录</h2><table><thead><tr><th>时间</th><th>操作</th><th>价格</th><th>金额</th></tr></thead><tbody id="tr"></tbody></table></div>

<div class="panel"><h2>规则</h2><div class="sub" style="line-height:1.9">
底仓 30% → 每周定投 1 万至总仓位 70% → 跌破 MA60/MA120 买 30% 战术仓 → 战术仓 +10% 卖出。<br>
本页每 3 秒刷新实时价；交易为模拟记录，不构成投资建议。</div></div>
</div>
<script>
const NAMES={base:'建底仓',dca:'定投',tac_buy:'买战术仓',tac_sell:'卖战术仓',reset:'重置'};
function fmt(n){return n.toLocaleString('zh-CN',{maximumFractionDigits:0})}
async function refresh(){
 try{
  const r=await fetch('/api/state'); const d=await r.json();
  if(d.error){document.getElementById('sig').textContent='数据错误: '+d.error;return}
  const q=d.quote;
  document.getElementById('px').textContent=q.price.toFixed(3);
  const chg=document.getElementById('chg'); chg.textContent=(q.change>=0?'+':'')+q.change.toFixed(3)+' ('+(q.pct>=0?'+':'')+q.pct.toFixed(2)+'%)';
  chg.className='chg '+(q.change>=0?'up':'down');
  document.getElementById('ohlc').textContent='今开 '+q.open.toFixed(3)+'  最高 '+q.high.toFixed(3)+'  最低 '+q.low.toFixed(3)+'  昨收 '+q.prev.toFixed(3);
  document.getElementById('tm').textContent=d.server_time;
  document.getElementById('start').textContent='模拟起始 '+d.portfolio.start+' · 初始资金 100 万';
  const s=document.getElementById('sig'); s.textContent=d.signal; s.className='signal '+d.level;
  document.getElementById('ma').textContent=d.ma60.toFixed(3)+' / '+d.ma120.toFixed(3);
  document.getElementById('total').textContent='¥'+fmt(d.portfolio.total);
  document.getElementById('pos').textContent=d.portfolio.pos_pct.toFixed(1)+'% / '+(d.portfolio.gain*100).toFixed(2)+'%';
  document.getElementById('cash').textContent='¥'+fmt(d.portfolio.cash)+' / '+fmt(d.portfolio.shares)+' 份';
  const tb=document.getElementById('tr'); tb.innerHTML='';
  d.trades.slice().reverse().forEach(t=>{tb.innerHTML+='<tr><td>'+t.time+'</td><td>'+(NAMES[t.action]||t.action)+'</td><td>'+t.price.toFixed(3)+'</td><td>¥'+fmt(t.amount)+'</td></tr>'});
 }catch(e){document.getElementById('sig').textContent='连接失败，检查服务是否运行';}
}
async function trade(a){
 const r=await fetch('/api/trade',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:a})});
 const d=await r.json(); if(!d.ok)alert(d.msg); refresh();
}
refresh(); setInterval(refresh,3000);
</script></body></html>'''


if __name__ == '__main__':
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f'服务启动：http://127.0.0.1:{port}')
    ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever()
