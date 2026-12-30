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


def generate_mt5_python_agent(
    ingest_url: str,
    bridge_key: str,
    poll_seconds: int = 15,
    server_hint: str = "",
    login_hint: str = "",
) -> str:
    heartbeat_url = ingest_url.replace("/ingest", "/heartbeat")
    return f'''r"""EdgeLedger Real-Time MetaTrader 5 Bridge Agent v3.1 (Windows / VPS — Strictly Read-Only).

Phase 13 Financial Integrity & Reliability Edition:
- Sends ALL canonical MT5 raw deals (trading executions + balance/deposit/withdrawal/credit/charge/commission)
  in safe, resumable batches of 100 with per-batch retry & exponential backoff.
- Uses durable committed broker-deal cursors (`last_committed_deal_at` & `last_committed_deal_id`)
  and `oldest_open_position_at` — NEVER wall-clock skipping uncommitted deals.
- Never reports sync success when any batch failed; exits non-zero on `--once` failure.
- Strictly read-only: never places, modifies, or closes orders.
"""
import argparse
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import MetaTrader5 as mt5

AGENT_VERSION = "3.1.0"
INGEST_URL = os.getenv("EDGELEDGER_INGEST_URL", "{ingest_url}")
HEARTBEAT_URL = os.getenv("EDGELEDGER_HEARTBEAT_URL", "{heartbeat_url}")
BRIDGE_KEY = os.getenv("EDGELEDGER_BRIDGE_KEY", "{bridge_key}")
POLL_SECONDS = int(os.getenv("EDGELEDGER_POLL_SECONDS", "{poll_seconds}"))
LOOKBACK_DAYS = int(os.getenv("EDGELEDGER_LOOKBACK_DAYS", "365"))
BATCH_SIZE = int(os.getenv("EDGELEDGER_BATCH_SIZE", "100"))
MAX_BATCH_RETRIES = int(os.getenv("EDGELEDGER_MAX_BATCH_RETRIES", "3"))

DEFAULT_SERVER_HINT = "{server_hint}"
DEFAULT_LOGIN_HINT = "{login_hint}"

COMMON_TERMINAL_PATHS = [
    r"C:\\Program Files\\Vantage International MT5\\terminal64.exe",
    r"C:\\Program Files\\Vantage Markets MT5\\terminal64.exe",
    r"C:\\Program Files\\VantageInternational MT5\\terminal64.exe",
    r"C:\\Program Files\\MetaTrader 5\\terminal64.exe",
]


def _ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _headers() -> dict:
    return {{"X-Bridge-Key": BRIDGE_KEY, "Content-Type": "application/json"}}


def _detect_terminal_path() -> str:
    override = os.getenv("MT5_TERMINAL_PATH", "").strip()
    if override:
        return override
    for candidate in COMMON_TERMINAL_PATHS:
        if Path(candidate).exists():
            return candidate
    return ""


def _init_mt5() -> bool:
    init_kwargs = {{}}
    term_path = _detect_terminal_path()
    if term_path:
        init_kwargs["path"] = term_path
        print(f"[{{_ts()}}] Using MT5 terminal: {{term_path}}")

    env_login = os.getenv("MT5_LOGIN", "").strip()
    env_password = os.getenv("MT5_PASSWORD", "").strip()
    env_server = os.getenv("MT5_SERVER", "").strip()
    if env_login and env_password and env_server:
        if not env_login.isdigit():
            print(f"[ERROR] MT5_LOGIN must be numeric (got '{{env_login}}').")
            return False
        init_kwargs["login"] = int(env_login)
        init_kwargs["password"] = env_password
        init_kwargs["server"] = env_server

    if mt5.initialize(**init_kwargs):
        return True

    err = mt5.last_error()
    err_code = err[0] if isinstance(err, (tuple, list)) and err else None
    print(f"[ERROR] mt5.initialize() failed: {{err}}")
    if err_code == -6:
        print("  -> Authorization failed (-6). Check MT5_SERVER, MT5_LOGIN, and Investor Password.")
    elif err_code in (-10003, -10004, -10005):
        print("  -> Terminal IPC failed. Open MT5 Desktop, log in, and keep it running.")
    return False


def fetch_account_snapshot() -> tuple[dict, list]:
    info = mt5.account_info()
    metrics = {{}}
    if info is not None:
        metrics = {{
            "login": str(info.login),
            "server": str(info.server),
            "currency": str(info.currency),
            "balance": round(float(info.balance), 2),
            "equity": round(float(info.equity), 2),
            "margin": round(float(getattr(info, "margin", 0)), 2),
            "free_margin": round(float(getattr(info, "margin_free", 0)), 2),
            "leverage": int(getattr(info, "leverage", 0)),
            "source": "windows_mt5_bridge",
        }}
    raw_positions = mt5.positions_get() or []
    positions = []
    for p in raw_positions:
        positions.append({{
            "ticket": str(p.ticket),
            "symbol": str(p.symbol).upper(),
            "direction": "long" if p.type == 0 else "short",
            "volume": float(p.volume),
            "open_price": float(p.price_open),
            "current_price": float(p.price_current),
            "stop_loss": float(p.sl) if p.sl else None,
            "take_profit": float(p.tp) if p.tp else None,
            "unrealized_pnl": round(float(p.profit), 2),
            "swap": round(float(p.swap), 2),
            "open_time": datetime.fromtimestamp(p.time, tz=timezone.utc).isoformat() if p.time else "",
        }})
    metrics["open_positions_count"] = len(positions)
    return metrics, positions


def fetch_canonical_deals(since_dt: datetime) -> list:
    now = datetime.now(timezone.utc) + timedelta(minutes=5)
    raw = mt5.history_deals_get(since_dt, now) or []
    out = []
    for d in raw:
        ts_sec = (float(d.time_msc) / 1000.0) if getattr(d, "time_msc", 0) else float(d.time)
        out.append({{
            "broker_deal_id": str(d.ticket),
            "position_id": str(getattr(d, "position_id", "") or ""),
            "order_id": str(getattr(d, "order", "") or ""),
            "symbol": str(getattr(d, "symbol", "") or ""),
            "deal_type": int(d.type),
            "entry_type": int(getattr(d, "entry", 0)),
            "executed_at": datetime.fromtimestamp(ts_sec, tz=timezone.utc).isoformat(),
            "price": str(getattr(d, "price", 0)),
            "volume": str(getattr(d, "volume", 0)),
            "commission": str(getattr(d, "commission", 0)),
            "fee": str(getattr(d, "fee", 0)),
            "swap": str(getattr(d, "swap", 0)),
            "profit": str(getattr(d, "profit", 0)),
            "comment": str(getattr(d, "comment", "") or ""),
        }})
    return out


def _parse_iso(val):
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def main():
    parser = argparse.ArgumentParser(description="EdgeLedger Read-Only MT5 Bridge Agent v3")
    parser.add_argument("--once", action="store_true", help="Run a single heartbeat + canonical sync cycle and exit")
    args = parser.parse_args()

    if not BRIDGE_KEY or BRIDGE_KEY == "PASTE_YOUR_BRIDGE_KEY_HERE":
        print("[ERROR] Missing Bridge Key. Generate one in EdgeLedger -> Brokers -> Bridge & Setup.")
        sys.exit(1)

    if not _init_mt5():
        sys.exit(1)

    info = mt5.account_info()
    if info is None:
        print(f"[ERROR] account_info() returned None: {{mt5.last_error()}}")
        mt5.shutdown()
        sys.exit(1)

    print(f"[{{_ts()}}] Read-Only MT5 Bridge v{{AGENT_VERSION}} connected to #{{info.login}} ({{info.server}})")
    if DEFAULT_SERVER_HINT and info.server.lower() != DEFAULT_SERVER_HINT.lower():
        print(f"[WARN] Terminal server '{{info.server}}' differs from EdgeLedger hint '{{DEFAULT_SERVER_HINT}}' (server enforces strict validation).")
    if DEFAULT_LOGIN_HINT and str(info.login) != DEFAULT_LOGIN_HINT:
        print(f"[WARN] Terminal login '#{{info.login}}' differs from EdgeLedger hint '#{{DEFAULT_LOGIN_HINT}}' (server enforces strict validation).")

    last_since = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
    first_cycle = True
    try:
        while True:
            try:
                metrics, positions = fetch_account_snapshot()
                with httpx.Client(timeout=45.0) as client:
                    # 1. Send heartbeat first so UI updates immediately & returns durable cursor
                    hb = client.post(
                        HEARTBEAT_URL,
                        headers=_headers(),
                        json={{
                            "source": "mt5_python_agent",
                            "agent_version": AGENT_VERSION,
                            "account_metrics": metrics,
                            "open_positions": positions,
                        }},
                    )
                    if hb.status_code == 409:
                        print(f"[ERROR] Identity mismatch (HTTP 409): {{hb.text[:240]}}")
                        if args.once:
                            sys.exit(1)
                        time.sleep(POLL_SECONDS)
                        continue
                    if hb.status_code == 401:
                        print("[ERROR] HTTP 401 Unauthorized — Bridge Key mismatch or rotated.")
                        if args.once:
                            sys.exit(1)
                        time.sleep(POLL_SECONDS)
                        continue
                    if hb.status_code == 200:
                        hb_data = hb.json()
                        print(f"[{{_ts()}}] Heartbeat OK | balance={{metrics.get('balance')}} {{metrics.get('currency')}} equity={{metrics.get('equity')}} open={{len(positions)}}")
                        if not first_cycle:
                            cursor_dt = _parse_iso(hb_data.get("last_committed_deal_at") or hb_data.get("sync_cursor_at"))
                            oldest_open_dt = _parse_iso(hb_data.get("oldest_open_position_at"))
                            if cursor_dt:
                                cand = cursor_dt - timedelta(minutes=5)
                                if oldest_open_dt and oldest_open_dt - timedelta(days=1) < cand:
                                    cand = oldest_open_dt - timedelta(days=1)
                                last_since = cand

                    # 2. Push canonical raw deals in safe, retried batches of BATCH_SIZE
                    deals = fetch_canonical_deals(last_since)
                    total_inserted = 0
                    total_skipped = 0
                    total_cf = 0
                    failed_batches = 0
                    sync_run_id = uuid.uuid4().hex[:16]
                    batches = [deals[i : i + BATCH_SIZE] for i in range(0, len(deals), BATCH_SIZE)]
                    batch_total = len(batches)
                    for idx, batch in enumerate(batches):
                        is_final = idx == (batch_total - 1)
                        payload_body = {{
                            "source": "mt5_python_agent",
                            "agent_version": AGENT_VERSION,
                            "account_metrics": metrics,
                            "open_positions": positions,
                            "deals": batch,
                            "sync_run_id": sync_run_id,
                            "batch_index": idx + 1,
                            "batch_total": batch_total,
                            "is_final_batch": is_final,
                            "had_batch_failures": failed_batches > 0,
                        }}
                        batch_ok = False
                        for attempt in range(1, MAX_BATCH_RETRIES + 1):
                            try:
                                r = client.post(INGEST_URL, headers=_headers(), json=payload_body)
                                if r.status_code == 200:
                                    d = r.json()
                                    if d.get("ok"):
                                        total_inserted += int(d.get("deals_inserted") or 0)
                                        total_skipped += int(d.get("deals_skipped") or 0)
                                        total_cf += int(d.get("cash_flows_imported") or 0)
                                        batch_ok = True
                                        break
                                    print(f"[WARN] Batch {{idx + 1}}/{{batch_total}} partial: {{d.get('message')}}")
                                    break
                                if r.status_code in (401, 409, 422):
                                    print(f"[ERROR] Batch {{idx + 1}}/{{batch_total}} rejected (HTTP {{r.status_code}}): {{r.text[:220]}}")
                                    break
                                print(f"[WARN] Batch {{idx + 1}}/{{batch_total}} attempt {{attempt}} HTTP {{r.status_code}}; retrying...")
                            except Exception as bexc:
                                print(f"[WARN] Batch {{idx + 1}}/{{batch_total}} attempt {{attempt}} failed: {{bexc}}")
                            if attempt < MAX_BATCH_RETRIES:
                                time.sleep(min(2 ** attempt, 8))
                        if not batch_ok:
                            failed_batches += 1
                            break
                    if failed_batches > 0:
                        print(f"[ERROR] Sync incomplete | failed_batches={{failed_batches}} committed_new={{total_inserted}} dupes={{total_skipped}} cash_flows={{total_cf}}")
                        if args.once:
                            sys.exit(1)
                    elif deals:
                        print(f"[{{_ts()}}] Canonical Sync OK | deals={{len(deals)}} new={{total_inserted}} dupes={{total_skipped}} cash_flows={{total_cf}}")
                        first_cycle = False
                    else:
                        first_cycle = False
            except Exception as exc:
                print(f"[ERROR] Cycle failed: {{exc}}")
                if args.once:
                    sys.exit(1)
            if args.once:
                break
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
