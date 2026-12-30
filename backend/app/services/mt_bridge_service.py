"""Real-Time MT4/MT5 Bridge Generator & Statement Parser.

Provides 100% genuine, zero-third-party-fee MT4/MT5 trade synchronization via:
1. Downloadable Windows Python MT5 Auto-Sync Agent (uses official `MetaTrader5` package,
   pushes deals every 15s to EdgeLedger's `/api/v1/brokers/ingest` with `X-Bridge-Key`).
2. Ready-to-compile MQL5/MQL4 Expert Advisor (posts closed deals in real time via WebRequest).
3. MT4/MT5 Detailed Statement HTML / CSV parser for immediate 1-click upload.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import re
from typing import Any


def generate_mt5_python_agent(ingest_url: str, bridge_key: str, poll_seconds: int = 15) -> str:
    return f'''"""EdgeLedger Real-Time MetaTrader 5 Sync Agent (Windows Desktop).

Setup:
  1. Open MetaTrader 5 Desktop on Windows and log in with your broker account
     (Investor / Read-Only password is recommended!).
  2. Install dependencies once:
       pip install MetaTrader5 httpx
  3. Run this script:
       python edgeledger_mt5_agent.py

Every {poll_seconds}s, it reads new closed deals from MT5 and pushes them securely
to your EdgeLedger journal over HTTPS with duplicate protection.
"""
import time
from datetime import datetime, timedelta, timezone
import httpx
import MetaTrader5 as mt5

INGEST_URL = "{ingest_url}"
BRIDGE_KEY = "{bridge_key}"
POLL_SECONDS = {poll_seconds}
LOOKBACK_DAYS = 90


def fetch_closed_deals(since_dt: datetime):
    now = datetime.now(timezone.utc) + timedelta(minutes=5)
    deals = mt5.history_deals_get(since_dt, now) or []
    # Pair entry (DEAL_ENTRY_IN=0) and exit (DEAL_ENTRY_OUT=1) deals by position_id
    by_pos = {{}}
    for d in deals:
        by_pos.setdefault(d.position_id, []).append(d)

    payload = []
    for pos_id, legs in by_pos.items():
        if not pos_id:
            continue
        legs.sort(key=lambda x: x.time_msc)
        ins = [l for l in legs if l.entry == 0]
        outs = [l for l in legs if l.entry in (1, 2)]
        if not ins:
            continue
        entry = ins[0]
        direction = "long" if entry.type == 0 else "short"
        entry_dt = datetime.fromtimestamp(entry.time, tz=timezone.utc).isoformat()
        qty = float(entry.volume)
        comm = sum(abs(float(l.commission)) for l in legs)
        swap = sum(float(l.swap) for l in legs)
        fee = sum(abs(float(l.fee)) for l in legs if hasattr(l, "fee"))
        if outs:
            exit_leg = outs[-1]
            exit_dt = datetime.fromtimestamp(exit_leg.time, tz=timezone.utc).isoformat()
            gross_pnl = sum(float(l.profit) for l in outs)
            net_pnl = gross_pnl - comm - fee + swap
            payload.append({{
                "external_id": f"mt5-pos-{{pos_id}}",
                "symbol": entry.symbol,
                "asset_class": "forex",
                "direction": direction,
                "status": "closed",
                "entry_time": entry_dt,
                "exit_time": exit_dt,
                "entry_price": str(entry.price),
                "exit_price": str(exit_leg.price),
                "quantity": str(qty),
                "commissions": str(round(comm, 4)),
                "fees": str(round(fee, 4)),
                "swap_charges": str(round(swap, 4)),
                "gross_pnl": str(round(gross_pnl, 4)),
                "net_pnl": str(round(net_pnl, 4)),
                "exchange": "MT5",
                "notes": f"MT5 position #{{pos_id}}",
            }})
        else:
            payload.append({{
                "external_id": f"mt5-open-{{pos_id}}",
                "symbol": entry.symbol,
                "asset_class": "forex",
                "direction": direction,
                "status": "open",
                "entry_time": entry_dt,
                "entry_price": str(entry.price),
                "quantity": str(qty),
                "commissions": str(round(comm, 4)),
                "exchange": "MT5",
                "notes": f"MT5 open position #{{pos_id}}",
            }})
    return payload


def main():
    if not mt5.initialize():
        raise SystemExit(f"MT5 initialize failed: {{mt5.last_error()}}. Open MT5 Desktop and log in first.")
    info = mt5.account_info()
    print(f"Connected to MT5 account #{{info.login}} ({{info.server}}) | syncing to EdgeLedger every {{POLL_SECONDS}}s...")
    last_since = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
    try:
        while True:
            trades = fetch_closed_deals(last_since)
            if trades:
                with httpx.Client(timeout=20.0) as client:
                    r = client.post(
                        INGEST_URL,
                        headers={{"X-Bridge-Key": BRIDGE_KEY, "Content-Type": "application/json"}},
                        json={{"source": "mt5_python_agent", "trades": trades}},
                    )
                if r.status_code == 200:
                    data = r.json()
                    print(f"[{{datetime.now().strftime('%H:%M:%S')}}] Synced: fetched={{data.get('fetched_count')}} imported={{data.get('imported_count')}} dupes={{data.get('skipped_duplicates')}}")
                    last_since = datetime.now(timezone.utc) - timedelta(days=2)
                else:
                    print(f"[ERROR] HTTP {{r.status_code}}: {{r.text[:200]}}")
            else:
                print(f"[{{datetime.now().strftime('%H:%M:%S')}}] No deals in window.")
            time.sleep(POLL_SECONDS)
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
'''


def generate_mql_ea_snippet(ingest_url: str, bridge_key: str, platform: str = "mt5") -> str:
    base_origin = ingest_url.split("/api/")[0]
    if platform == "mt4":
        return f'''// EdgeLedger MT4 Real-Time Bridge Note
// 1. In MT4: Tools -> Options -> Expert Advisors -> Allow WebRequest for: {base_origin}
// 2. Place in MQL4/Experts/EdgeLedgerBridge.mq4, compile (F7), attach to any chart.
#property strict
input string IngestUrl = "{ingest_url}";
input string BridgeKey = "{bridge_key}";
input int    PollSeconds = 30;
int lastHistoryTotal = 0;

int OnInit() {{ EventSetTimer(PollSeconds); return INIT_SUCCEEDED; }}
void OnDeinit(const int reason) {{ EventKillTimer(); }}

void OnTimer() {{
   int total = OrdersHistoryTotal();
   if (total == lastHistoryTotal) return;
   string json = "{{\\"source\\":\\"mt4_ea\\",\\"trades\\":[";
   bool first = true;
   for (int i = MathMax(0, total - 100); i < total; i++) {{
      if (!OrderSelect(i, SELECT_BY_POS, MODE_HISTORY)) continue;
      if (OrderType() != OP_BUY && OrderType() != OP_SELL) continue;
      string dir = (OrderType() == OP_BUY) ? "long" : "short";
      string et = TimeToString(OrderOpenTime(), TIME_DATE|TIME_SECONDS);
      string xt = TimeToString(OrderCloseTime(), TIME_DATE|TIME_SECONDS);
      StringReplace(et, ".", "-"); StringReplace(xt, ".", "-");
      StringReplace(et, " ", "T"); StringReplace(xt, " ", "T");
      if (!first) json += ",";
      first = false;
      json += StringFormat(
         "{{\\"external_id\\":\\"mt4-%d\\",\\"symbol\\":\\"%s\\",\\"asset_class\\":\\"forex\\",\\"direction\\":\\"%s\\",\\"status\\":\\"closed\\",\\"entry_time\\":\\"%sZ\\",\\"exit_time\\":\\"%sZ\\",\\"entry_price\\":\\"%.5f\\",\\"exit_price\\":\\"%.5f\\",\\"quantity\\":\\"%.2f\\",\\"commissions\\":\\"%.2f\\",\\"swap_charges\\":\\"%.2f\\",\\"gross_pnl\\":\\"%.2f\\",\\"net_pnl\\":\\"%.2f\\"}}",
         OrderTicket(), OrderSymbol(), dir, et, xt, OrderOpenPrice(), OrderClosePrice(),
         OrderLots(), MathAbs(OrderCommission()), OrderSwap(), OrderProfit(),
         OrderProfit() + OrderCommission() + OrderSwap()
      );
   }}
   json += "]}}";
   char data[]; char result[]; string headers = "Content-Type: application/json\\r\\nX-Bridge-Key: " + BridgeKey + "\\r\\n";
   StringToCharArray(json, data, 0, WHOLE_ARRAY, CP_UTF8);
   ArrayResize(data, ArraySize(data) - 1);
   string resHeaders;
   if (WebRequest("POST", IngestUrl, headers, 10000, data, result, resHeaders) == 200)
      lastHistoryTotal = total;
}}'''

    return f'''// EdgeLedger MT5 Real-Time Bridge EA
// 1. In MT5: Tools -> Options -> Expert Advisors -> Allow WebRequest for: {base_origin}
// 2. Place in MQL5/Experts/EdgeLedgerBridge.mq5, compile (F7), attach to any chart.
#property strict
input string IngestUrl = "{ingest_url}";
input string BridgeKey = "{bridge_key}";
input int    PollSeconds = 30;

int OnInit() {{ EventSetTimer(PollSeconds); SyncRecentDeals(); return INIT_SUCCEEDED; }}
void OnDeinit(const int reason) {{ EventKillTimer(); }}
void OnTradeTransaction(const MqlTradeTransaction& trans, const MqlTradeRequest& req, const MqlTradeResult& res) {{
   if (trans.type == TRADE_TRANSACTION_DEAL_ADD) SyncRecentDeals();
}}
void OnTimer() {{ SyncRecentDeals(); }}

void SyncRecentDeals() {{
   if (!HistorySelect(TimeCurrent() - 86400 * 30, TimeCurrent() + 300)) return;
   int total = HistoryDealsTotal();
   string json = "{{\\"source\\":\\"mt5_ea\\",\\"trades\\":[";
   bool first = true;
   for (int i = MathMax(0, total - 100); i < total; i++) {{
      ulong ticket = HistoryDealGetTicket(i);
      long entry = HistoryDealGetInteger(ticket, DEAL_ENTRY);
      long type = HistoryDealGetInteger(ticket, DEAL_TYPE);
      if (entry != DEAL_ENTRY_OUT || (type != DEAL_TYPE_BUY && type != DEAL_TYPE_SELL)) continue;
      string dir = (type == DEAL_TYPE_SELL) ? "long" : "short"; // exit SELL closes a LONG
      string dt = TimeToString((datetime)HistoryDealGetInteger(ticket, DEAL_TIME), TIME_DATE|TIME_SECONDS);
      StringReplace(dt, ".", "-"); StringReplace(dt, " ", "T");
      double profit = HistoryDealGetDouble(ticket, DEAL_PROFIT);
      double comm = MathAbs(HistoryDealGetDouble(ticket, DEAL_COMMISSION));
      double swap = HistoryDealGetDouble(ticket, DEAL_SWAP);
      if (!first) json += ",";
      first = false;
      json += StringFormat(
         "{{\\"external_id\\":\\"mt5-deal-%I64u\\",\\"symbol\\":\\"%s\\",\\"asset_class\\":\\"forex\\",\\"direction\\":\\"%s\\",\\"status\\":\\"closed\\",\\"entry_time\\":\\"%sZ\\",\\"exit_time\\":\\"%sZ\\",\\"entry_price\\":\\"%.5f\\",\\"exit_price\\":\\"%.5f\\",\\"quantity\\":\\"%.2f\\",\\"commissions\\":\\"%.2f\\",\\"swap_charges\\":\\"%.2f\\",\\"gross_pnl\\":\\"%.2f\\",\\"net_pnl\\":\\"%.2f\\"}}",
         ticket, HistoryDealGetString(ticket, DEAL_SYMBOL), dir, dt, dt,
         HistoryDealGetDouble(ticket, DEAL_PRICE), HistoryDealGetDouble(ticket, DEAL_PRICE),
         HistoryDealGetDouble(ticket, DEAL_VOLUME), comm, swap, profit, profit - comm + swap
      );
   }}
   json += "]}}";
   char data[]; char result[]; string headers = "Content-Type: application/json\\r\\nX-Bridge-Key: " + BridgeKey + "\\r\\n";
   StringToCharArray(json, data, 0, WHOLE_ARRAY, CP_UTF8);
   ArrayResize(data, ArraySize(data) - 1);
   string resHeaders;
   WebRequest("POST", IngestUrl, headers, 10000, data, result, resHeaders);
}}'''


def parse_mt_html_statement(raw_text: str) -> list[dict[str, Any]]:
    """Parse standard MT4 / MT5 HTML Detailed Statement reports into normalized closed trades."""
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", raw_text, flags=re.IGNORECASE | re.DOTALL)
    trades: list[dict[str, Any]] = []
    for row in rows:
        cells = [
            re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", c)).strip()
            for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.IGNORECASE | re.DOTALL)
        ]
        # Standard MT4/MT5 closed trade row has >= 12 cells: ticket/time, type(buy/sell), size, symbol, price, sl, tp, close_time, close_price, comm, swap, profit
        if len(cells) < 12:
            continue
        row_type = ""
        type_idx = -1
        for idx, c in enumerate(cells[:5]):
            if c.lower() in ("buy", "sell"):
                row_type = c.lower()
                type_idx = idx
                break
        if not row_type:
            continue
        try:
            # MT4: [Ticket, OpenTime, Type, Size, Item, Price, S/L, T/P, CloseTime, Price, Comm, Taxes, Swap, Profit]
            if type_idx == 2 and len(cells) >= 13:
                ticket = cells[0]
                open_time = cells[1]
                qty = Decimal(cells[3].replace(" ", "").replace(",", ""))
                sym = cells[4].upper()
                open_px = Decimal(cells[5].replace(" ", "").replace(",", ""))
                close_time = cells[8]
                close_px = Decimal(cells[9].replace(" ", "").replace(",", ""))
                comm = abs(Decimal(cells[10].replace(" ", "").replace(",", "") or "0"))
                swap = Decimal(cells[-2].replace(" ", "").replace(",", "") or "0")
                profit = Decimal(cells[-1].replace(" ", "").replace(",", "") or "0")
            # MT5: [Time, Position, Symbol, Type, Volume, Price, S/L, T/P, Time, Price, Comm, Swap, Profit]
            elif type_idx == 3 and len(cells) >= 12:
                open_time = cells[0]
                ticket = cells[1]
                sym = cells[2].upper()
                qty = Decimal(cells[4].replace(" ", "").replace(",", ""))
                open_px = Decimal(cells[5].replace(" ", "").replace(",", ""))
                close_time = cells[8]
                close_px = Decimal(cells[9].replace(" ", "").replace(",", ""))
                comm = abs(Decimal(cells[10].replace(" ", "").replace(",", "") or "0"))
                swap = Decimal(cells[11].replace(" ", "").replace(",", "") or "0")
                profit = Decimal(cells[12].replace(" ", "").replace(",", "") or "0")
            else:
                continue
            if not sym or qty <= 0:
                continue
            entry_dt = _parse_mt_dt(open_time)
            exit_dt = _parse_mt_dt(close_time) or entry_dt
            trades.append({
                "external_id": f"mt-stmt-{ticket}",
                "symbol": sym,
                "asset_class": "forex",
                "direction": "long" if row_type == "buy" else "short",
                "status": "closed",
                "entry_time": entry_dt.isoformat(),
                "exit_time": exit_dt.isoformat(),
                "entry_price": str(open_px),
                "exit_price": str(close_px),
                "quantity": str(qty),
                "commissions": str(comm),
                "swap_charges": str(swap),
                "gross_pnl": str(profit),
                "net_pnl": str(profit - comm + swap),
                "exchange": "MT_STATEMENT",
            })
        except Exception:
            continue
    return trades


def _parse_mt_dt(val: str) -> datetime:
    cleaned = val.strip().replace(".", "-")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return datetime.now(timezone.utc)
