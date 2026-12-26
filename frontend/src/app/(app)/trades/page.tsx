"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  useReactTable,
  getCoreRowModel,
  flexRender,
  ColumnDef,
  VisibilityState,
} from "@tanstack/react-table";
import {
  Plus,
  Search,
  Download,
  Trash2,
  CheckCheck,
  Merge,
  Columns3,
  ChevronLeft,
  ChevronRight,
  ArrowUpDown,
} from "lucide-react";
import { apiFetch, API_BASE, buildQuery } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import {
  Badge,
  Button,
  Card,
  Input,
  Label,
  Modal,
  Select,
  Textarea,
} from "@/components/ui/primitives";
import {
  assetClassLabel,
  cn,
  formatCurrency,
  formatDateTime,
  formatDuration,
  pnlClass,
  sessionLabel,
} from "@/lib/utils";

export default function TradesPage() {
  const qc = useQueryClient();
  const { user, toast } = useAppStore();
  const currency = user?.preferences?.base_currency || "USD";

  const [page, setPage] = useState(1);
  const [sortBy, setSortBy] = useState("entry_time");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [search, setSearch] = useState("");
  const [accountId, setAccountId] = useState("");
  const [assetClass, setAssetClass] = useState("");
  const [direction, setDirection] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [columnVisibility, setColumnVisibility] = useState<VisibilityState>({});
  const [showColsMenu, setShowColsMenu] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);

  const { data: accounts = [] } = useQuery({
    queryKey: ["accounts"],
    queryFn: () => apiFetch("/api/v1/accounts"),
  });
  const { data: strategies = [] } = useQuery({
    queryKey: ["strategies"],
    queryFn: () => apiFetch("/api/v1/strategies"),
  });

  const qs = buildQuery({
    page,
    page_size: 20,
    sort_by: sortBy,
    sort_dir: sortDir,
    search,
    account_id: accountId,
    asset_class: assetClass,
    direction,
    status: statusFilter,
  });

  const { data, isLoading } = useQuery({
    queryKey: ["trades", qs],
    queryFn: () => apiFetch(`/api/v1/trades${qs}`),
  });

  const trades = data?.items || [];

  const [form, setForm] = useState({
    account_id: "",
    strategy_id: "",
    symbol: "AAPL",
    exchange: "NASDAQ",
    asset_class: "stocks",
    direction: "long",
    entry_time: new Date().toISOString().slice(0, 16),
    exit_time: "",
    entry_price: "",
    exit_price: "",
    quantity: "10",
    contract_multiplier: "1",
    stop_loss: "",
    profit_target: "",
    commissions: "0",
    fees: "0",
    trading_session: "new_york",
    emotional_state: "",
    notes: "",
  });

  const createMut = useMutation({
    mutationFn: (payload: any) =>
      apiFetch("/api/v1/trades", { method: "POST", body: JSON.stringify(payload) }),
    onSuccess: () => {
      toast({ title: "Trade recorded", description: "Portfolio metrics recalculated." });
      qc.invalidateQueries({ queryKey: ["trades"] });
      qc.invalidateQueries({ queryKey: ["dashboard-summary"] });
      qc.invalidateQueries({ queryKey: ["accounts"] });
      setCreateOpen(false);
    },
    onError: (err: any) => toast({ title: "Error creating trade", description: err.message, variant: "error" }),
  });

  const bulkMut = useMutation({
    mutationFn: (payload: any) =>
      apiFetch("/api/v1/trades/bulk", { method: "POST", body: JSON.stringify(payload) }),
    onSuccess: (res: any) => {
      toast({ title: "Bulk action completed", description: `${res.affected} trades updated.` });
      setSelectedIds([]);
      qc.invalidateQueries();
    },
  });

  const mergeMut = useMutation({
    mutationFn: (ids: string[]) =>
      apiFetch("/api/v1/trades/merge", { method: "POST", body: JSON.stringify({ trade_ids: ids }) }),
    onSuccess: () => {
      toast({ title: "Trades merged into single reconstructed trade" });
      setSelectedIds([]);
      qc.invalidateQueries();
    },
    onError: (err: any) => toast({ title: "Merge failed", description: err.message, variant: "error" }),
  });

  const toggleSort = (col: string) => {
    if (sortBy === col) setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    else {
      setSortBy(col);
      setSortDir("desc");
    }
  };

  const toggleSelect = (id: string) =>
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  const columns = useMemo<ColumnDef<any>[]>(
    () => [
      {
        id: "select",
        header: () => (
          <input
            type="checkbox"
            checked={trades.length > 0 && selectedIds.length === trades.length}
            onChange={(e) => setSelectedIds(e.target.checked ? trades.map((t: any) => t.id) : [])}
          />
        ),
        cell: ({ row }) => (
          <input
            type="checkbox"
            checked={selectedIds.includes(row.original.id)}
            onChange={() => toggleSelect(row.original.id)}
          />
        ),
      },
      {
        accessorKey: "symbol",
        header: () => (
          <button onClick={() => toggleSort("symbol")} className="inline-flex items-center gap-1 hover:text-foreground">
            Symbol <ArrowUpDown className="h-3 w-3" />
          </button>
        ),
        cell: ({ row }) => (
          <Link href={`/trades/${row.original.id}`} className="font-semibold text-foreground hover:text-accent">
            {row.original.symbol}
            {row.original.is_synthetic_demo && (
              <span className="ml-1.5 text-[9px] px-1 py-0.5 rounded bg-amber-500/15 text-amber-500">DEMO</span>
            )}
          </Link>
        ),
      },
      {
        accessorKey: "direction",
        header: "Side",
        cell: ({ row }) => (
          <Badge variant={row.original.direction === "long" ? "profit" : "loss"}>
            {row.original.direction.toUpperCase()}
          </Badge>
        ),
      },
      {
        accessorKey: "asset_class",
        header: "Market",
        cell: ({ row }) => <span className="text-muted">{assetClassLabel(row.original.asset_class)}</span>,
      },
      {
        accessorKey: "entry_time",
        header: () => (
          <button onClick={() => toggleSort("entry_time")} className="inline-flex items-center gap-1 hover:text-foreground">
            Entry <ArrowUpDown className="h-3 w-3" />
          </button>
        ),
        cell: ({ row }) => <span className="font-mono text-[11px]">{formatDateTime(row.original.entry_time)}</span>,
      },
      {
        accessorKey: "entry_price",
        header: "Entry Px",
        cell: ({ row }) => <span className="font-mono tabular-nums">{row.original.entry_price}</span>,
      },
      {
        accessorKey: "exit_price",
        header: "Exit Px",
        cell: ({ row }) => <span className="font-mono tabular-nums">{row.original.exit_price ?? "—"}</span>,
      },
      {
        accessorKey: "quantity",
        header: "Qty",
        cell: ({ row }) => <span className="font-mono tabular-nums">{row.original.quantity}</span>,
      },
      {
        accessorKey: "r_multiple",
        header: () => (
          <button onClick={() => toggleSort("r_multiple")} className="inline-flex items-center gap-1 hover:text-foreground">
            R-Mult <ArrowUpDown className="h-3 w-3" />
          </button>
        ),
        cell: ({ row }) => (
          <span className={cn("font-mono tabular-nums", pnlClass(row.original.r_multiple))}>
            {row.original.r_multiple !== null ? `${row.original.r_multiple}R` : "—"}
          </span>
        ),
      },
      {
        accessorKey: "net_pnl",
        header: () => (
          <button onClick={() => toggleSort("net_pnl")} className="inline-flex items-center gap-1 hover:text-foreground">
            Net P&amp;L <ArrowUpDown className="h-3 w-3" />
          </button>
        ),
        cell: ({ row }) => (
          <span className={cn("font-mono font-semibold tabular-nums", pnlClass(row.original.net_pnl))}>
            {formatCurrency(row.original.net_pnl, currency, true)}
          </span>
        ),
      },
      {
        accessorKey: "holding_duration_seconds",
        header: "Duration",
        cell: ({ row }) => <span className="text-muted">{formatDuration(row.original.holding_duration_seconds)}</span>,
      },
      {
        accessorKey: "trading_session",
        header: "Session",
        cell: ({ row }) => <span className="text-muted">{sessionLabel(row.original.trading_session)}</span>,
      },
      {
        accessorKey: "status",
        header: "Status",
        cell: ({ row }) => <Badge variant={row.original.status === "open" ? "accent" : "outline"}>{row.original.status}</Badge>,
      },
      {
        accessorKey: "review_status",
        header: "Review",
        cell: ({ row }) => (
          <Badge variant={row.original.review_status === "reviewed" ? "profit" : "outline"}>
            {row.original.review_status}
          </Badge>
        ),
      },
    ],
    [trades, selectedIds, currency, sortBy, sortDir]
  );

  const table = useReactTable({
    data: trades,
    columns,
    state: { columnVisibility },
    onColumnVisibilityChange: setColumnVisibility,
    getCoreRowModel: getCoreRowModel(),
  });

  const handleExport = (fmt: "csv" | "xlsx") => {
    const token = localStorage.getItem("edgeledger_token") || "";
    const url = `${API_BASE}/api/v1/trades/export?fmt=${fmt}${accountId ? `&account_id=${accountId}` : ""}`;
    fetch(url, { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => r.blob())
      .then((blob) => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `edgeledger_trades.${fmt}`;
        a.click();
      });
  };

  const submitCreate = (e: React.FormEvent) => {
    e.preventDefault();
    const aid = form.account_id || accounts[0]?.id;
    if (!aid) {
      toast({ title: "Create a trading account first", variant: "error" });
      return;
    }
    createMut.mutate({
      account_id: aid,
      strategy_id: form.strategy_id || null,
      symbol: form.symbol,
      exchange: form.exchange,
      asset_class: form.asset_class,
      direction: form.direction,
      entry_time: new Date(form.entry_time).toISOString(),
      exit_time: form.exit_time ? new Date(form.exit_time).toISOString() : null,
      entry_price: Number(form.entry_price),
      exit_price: form.exit_price ? Number(form.exit_price) : null,
      quantity: Number(form.quantity),
      contract_multiplier: Number(form.contract_multiplier) || 1,
      stop_loss: form.stop_loss ? Number(form.stop_loss) : null,
      profit_target: form.profit_target ? Number(form.profit_target) : null,
      commissions: Number(form.commissions) || 0,
      fees: Number(form.fees) || 0,
      trading_session: form.trading_session,
      emotional_state: form.emotional_state,
      notes: form.notes,
    });
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight">All Trades</h1>
          <p className="text-xs text-muted">{data?.total ?? 0} total execution records across your accounts.</p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <div className="relative">
            <Button variant="outline" size="sm" onClick={() => setShowColsMenu((v) => !v)}>
              <Columns3 className="h-3.5 w-3.5" /> Columns
            </Button>
            {showColsMenu && (
              <div className="absolute right-0 mt-1 w-44 rounded-xl border border-border bg-surface p-2 shadow-xl z-20 space-y-1 text-xs">
                {table.getAllLeafColumns().filter((c) => c.id !== "select").map((col) => (
                  <label key={col.id} className="flex items-center gap-2 px-1.5 py-1 rounded hover:bg-elevated cursor-pointer">
                    <input
                      type="checkbox"
                      checked={col.getIsVisible()}
                      onChange={col.getToggleVisibilityHandler()}
                    />
                    <span className="capitalize">{col.id.replace(/_/g, " ")}</span>
                  </label>
                ))}
              </div>
            )}
          </div>
          <Button variant="outline" size="sm" onClick={() => handleExport("csv")}>
            <Download className="h-3.5 w-3.5" /> CSV
          </Button>
          <Button variant="outline" size="sm" onClick={() => handleExport("xlsx")}>
            <Download className="h-3.5 w-3.5" /> Excel
          </Button>
          <Button size="sm" onClick={() => setCreateOpen(true)}>
            <Plus className="h-3.5 w-3.5" /> Add Trade
          </Button>
        </div>
      </div>

      {/* Filters */}
      <Card className="p-3 grid grid-cols-2 sm:grid-cols-5 gap-2">
        <div className="relative col-span-2 sm:col-span-1">
          <Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-muted" />
          <Input placeholder="Search symbol/notes…" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} className="pl-8 h-8 text-xs" />
        </div>
        <Select value={accountId} onChange={(e) => { setAccountId(e.target.value); setPage(1); }} className="h-8 text-xs">
          <option value="">All Accounts</option>
          {accounts.map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </Select>
        <Select value={assetClass} onChange={(e) => { setAssetClass(e.target.value); setPage(1); }} className="h-8 text-xs">
          <option value="">All Markets</option>
          <option value="stocks">Stocks</option>
          <option value="futures">Futures</option>
          <option value="forex">Forex</option>
          <option value="options">Options</option>
          <option value="crypto">Crypto</option>
          <option value="indian_equity">NSE/BSE Equity</option>
          <option value="indian_fno">NSE/BSE F&amp;O</option>
        </Select>
        <Select value={direction} onChange={(e) => { setDirection(e.target.value); setPage(1); }} className="h-8 text-xs">
          <option value="">Long &amp; Short</option>
          <option value="long">Long</option>
          <option value="short">Short</option>
        </Select>
        <Select value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); setPage(1); }} className="h-8 text-xs">
          <option value="">All Status</option>
          <option value="closed">Closed</option>
          <option value="open">Open</option>
          <option value="partial">Partial</option>
        </Select>
      </Card>

      {/* Bulk actions */}
      {selectedIds.length > 0 && (
        <div className="flex items-center justify-between gap-2 rounded-xl border border-accent/40 bg-accent/10 px-4 py-2 text-xs">
          <span className="font-medium">{selectedIds.length} trade(s) selected</span>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="secondary" onClick={() => bulkMut.mutate({ trade_ids: selectedIds, action: "mark_reviewed" })}>
              <CheckCheck className="h-3.5 w-3.5" /> Mark Reviewed
            </Button>
            {selectedIds.length >= 2 && (
              <Button size="sm" variant="secondary" onClick={() => mergeMut.mutate(selectedIds)}>
                <Merge className="h-3.5 w-3.5" /> Merge
              </Button>
            )}
            <Button size="sm" variant="danger" onClick={() => bulkMut.mutate({ trade_ids: selectedIds, action: "delete" })}>
              <Trash2 className="h-3.5 w-3.5" /> Delete
            </Button>
          </div>
        </div>
      )}

      {/* Table */}
      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="bg-elevated/60 border-b border-border text-muted">
              {table.getHeaderGroups().map((hg) => (
                <tr key={hg.id}>
                  {hg.headers.map((h) => (
                    <th key={h.id} className="text-left px-3 py-2.5 font-medium whitespace-nowrap">
                      {h.isPlaceholder ? null : flexRender(h.column.columnDef.header, h.getContext())}
                    </th>
                  ))}
                </tr>
              ))}
            </thead>
            <tbody>
              {isLoading ? (
                <tr><td colSpan={14} className="px-4 py-8 text-center text-muted">Loading trades…</td></tr>
              ) : trades.length === 0 ? (
                <tr><td colSpan={14} className="px-4 py-10 text-center text-muted">No trades found. Click “Add Trade” or import a CSV file.</td></tr>
              ) : (
                table.getRowModel().rows.map((row) => (
                  <tr key={row.id} className="border-b border-border/50 hover:bg-elevated/30 transition-colors">
                    {row.getVisibleCells().map((cell) => (
                      <td key={cell.id} className="px-3 py-2.5 whitespace-nowrap">
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </td>
                    ))}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        <div className="flex items-center justify-between px-4 py-2.5 border-t border-border text-xs text-muted">
          <span>
            Page {data?.page || 1} of {data?.total_pages || 1} ({data?.total || 0} total)
          </span>
          <div className="flex items-center gap-1.5">
            <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
              <ChevronLeft className="h-3.5 w-3.5" /> Prev
            </Button>
            <Button size="sm" variant="outline" disabled={page >= (data?.total_pages || 1)} onClick={() => setPage((p) => p + 1)}>
              Next <ChevronRight className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
      </Card>

      {/* Manual Trade Modal */}
      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Log Manual Trade" wide>
        <form onSubmit={submitCreate} className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
          <div>
            <Label>Account</Label>
            <Select value={form.account_id || accounts[0]?.id || ""} onChange={(e) => setForm({ ...form, account_id: e.target.value })}>
              {accounts.map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}
            </Select>
          </div>
          <div>
            <Label>Symbol</Label>
            <Input required value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value.toUpperCase() })} />
          </div>
          <div>
            <Label>Asset Class</Label>
            <Select value={form.asset_class} onChange={(e) => setForm({ ...form, asset_class: e.target.value })}>
              <option value="stocks">Stocks</option>
              <option value="futures">Futures</option>
              <option value="forex">Forex</option>
              <option value="options">Options</option>
              <option value="crypto">Crypto</option>
              <option value="cfd">CFDs</option>
              <option value="indian_equity">NSE/BSE Equity</option>
              <option value="indian_fno">NSE/BSE F&amp;O</option>
            </Select>
          </div>
          <div>
            <Label>Direction</Label>
            <Select value={form.direction} onChange={(e) => setForm({ ...form, direction: e.target.value })}>
              <option value="long">Long</option>
              <option value="short">Short</option>
            </Select>
          </div>
          <div>
            <Label>Entry Time</Label>
            <Input type="datetime-local" required value={form.entry_time} onChange={(e) => setForm({ ...form, entry_time: e.target.value })} />
          </div>
          <div>
            <Label>Exit Time (blank = open)</Label>
            <Input type="datetime-local" value={form.exit_time} onChange={(e) => setForm({ ...form, exit_time: e.target.value })} />
          </div>
          <div>
            <Label>Entry Price</Label>
            <Input type="number" step="any" required value={form.entry_price} onChange={(e) => setForm({ ...form, entry_price: e.target.value })} />
          </div>
          <div>
            <Label>Exit Price</Label>
            <Input type="number" step="any" value={form.exit_price} onChange={(e) => setForm({ ...form, exit_price: e.target.value })} />
          </div>
          <div>
            <Label>Quantity</Label>
            <Input type="number" step="any" required value={form.quantity} onChange={(e) => setForm({ ...form, quantity: e.target.value })} />
          </div>
          <div>
            <Label>Contract Multiplier</Label>
            <Input type="number" step="any" value={form.contract_multiplier} onChange={(e) => setForm({ ...form, contract_multiplier: e.target.value })} />
          </div>
          <div>
            <Label>Stop Loss</Label>
            <Input type="number" step="any" value={form.stop_loss} onChange={(e) => setForm({ ...form, stop_loss: e.target.value })} />
          </div>
          <div>
            <Label>Profit Target</Label>
            <Input type="number" step="any" value={form.profit_target} onChange={(e) => setForm({ ...form, profit_target: e.target.value })} />
          </div>
          <div>
            <Label>Commissions</Label>
            <Input type="number" step="any" value={form.commissions} onChange={(e) => setForm({ ...form, commissions: e.target.value })} />
          </div>
          <div>
            <Label>Fees / Taxes</Label>
            <Input type="number" step="any" value={form.fees} onChange={(e) => setForm({ ...form, fees: e.target.value })} />
          </div>
          <div>
            <Label>Strategy</Label>
            <Select value={form.strategy_id} onChange={(e) => setForm({ ...form, strategy_id: e.target.value })}>
              <option value="">None</option>
              {strategies.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </Select>
          </div>
          <div className="sm:col-span-3">
            <Label>Notes</Label>
            <Textarea rows={3} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </div>
          <div className="sm:col-span-3 flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={createMut.isPending}>
              {createMut.isPending ? "Saving…" : "Save Trade"}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
