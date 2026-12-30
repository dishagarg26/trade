import { TrendingUp, ShieldCheck, BarChart2, Brain, Activity, Plug, Sparkles } from "lucide-react";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-screen grid lg:grid-cols-2 bg-transparent relative overflow-hidden">
      {/* Left branding hero panel */}
      <div className="hidden lg:flex flex-col justify-between p-10 bg-[#070B18] border-r border-indigo-400/20 relative overflow-hidden text-slate-100">
        {/* Animated aurora orbs + subtle grid */}
        <div className="absolute inset-0 bg-grid-pattern opacity-40 pointer-events-none" />
        <div className="absolute -top-24 -left-24 h-80 w-80 rounded-full bg-indigo-600/30 blur-[90px] animate-float-slow pointer-events-none" />
        <div className="absolute top-1/3 -right-24 h-72 w-72 rounded-full bg-cyan-500/25 blur-[90px] animate-float-slow pointer-events-none" style={{ animationDelay: "3s" }} />
        <div className="absolute -bottom-20 left-1/4 h-72 w-72 rounded-full bg-fuchsia-600/25 blur-[90px] animate-float-slow pointer-events-none" style={{ animationDelay: "5s" }} />

        <div className="relative z-10 flex items-center gap-3">
          <div className="h-10 w-10 rounded-xl bg-gradient-to-br from-indigo-500 via-violet-500 to-cyan-400 flex items-center justify-center text-white shadow-[0_8px_24px_-4px_rgba(99,102,241,0.7)]">
            <TrendingUp className="h-5 w-5" />
          </div>
          <div>
            <div className="text-xl font-extrabold tracking-tight text-gradient">EdgeLedger</div>
            <div className="text-xs text-slate-400">Precision Trading Journal &amp; Quant Analytics</div>
          </div>
        </div>

        <div className="relative z-10 space-y-6 max-w-md">
          <div className="inline-flex items-center gap-2 rounded-full border border-cyan-400/30 bg-cyan-500/10 px-3 py-1 text-[11px] font-medium text-cyan-300">
            <Sparkles className="h-3.5 w-3.5" /> Multi-Asset · Live MT5 Bridge · Grounded AI
          </div>
          <h1 className="text-4xl font-extrabold tracking-tight leading-[1.12]">
            Turn every execution into a{" "}
            <span className="bg-gradient-to-r from-indigo-400 via-fuchsia-400 to-cyan-300 bg-clip-text text-transparent">
              measurable edge.
            </span>
          </h1>
          <p className="text-sm text-slate-300/85 leading-relaxed">
            Built for active forex, futures, stocks, options, crypto, and NSE/BSE traders.
            Decimal-safe trade reconstruction, real-time broker sync, anti-look-ahead backtesting,
            and grounded AI reviews.
          </p>

          <div className="grid grid-cols-3 gap-2.5 pt-1">
            <div className="rounded-xl border border-indigo-400/25 bg-indigo-500/10 p-3 backdrop-blur-sm">
              <BarChart2 className="h-4 w-4 text-indigo-300 mb-1.5" />
              <div className="text-xs font-semibold text-white">16+ Reports</div>
              <div className="text-[10px] text-slate-400">Heatmaps &amp; R</div>
            </div>
            <div className="rounded-xl border border-cyan-400/25 bg-cyan-500/10 p-3 backdrop-blur-sm">
              <Plug className="h-4 w-4 text-cyan-300 mb-1.5" />
              <div className="text-xs font-semibold text-white">Live Bridge</div>
              <div className="text-[10px] text-slate-400">MT5 · Binance</div>
            </div>
            <div className="rounded-xl border border-fuchsia-400/25 bg-fuchsia-500/10 p-3 backdrop-blur-sm">
              <Activity className="h-4 w-4 text-fuchsia-300 mb-1.5" />
              <div className="text-xs font-semibold text-white">Live Market</div>
              <div className="text-[10px] text-slate-400">Real-time WS</div>
            </div>
          </div>

          <div className="grid gap-2.5 pt-1">
            {[
              { icon: Brain, color: "bg-fuchsia-500/15 text-fuchsia-300 border-fuchsia-400/25", text: "Grounded AI assistant & psychology-to-P&L correlation" },
              { icon: ShieldCheck, color: "bg-emerald-500/15 text-emerald-300 border-emerald-400/25", text: "Strict user isolation & encrypted read-only broker keys" },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <div key={item.text} className="flex items-center gap-3 text-xs text-slate-200/90">
                  <div className={`h-7 w-7 rounded-lg border flex items-center justify-center shrink-0 ${item.color}`}>
                    <Icon className="h-3.5 w-3.5" />
                  </div>
                  <span>{item.text}</span>
                </div>
              );
            })}
          </div>
        </div>

        <div className="relative z-10 text-[11px] text-slate-400">
          EdgeLedger Platform · Real database analytics · Zero fabricated returns
        </div>
      </div>

      {/* Right form panel */}
      <div className="flex items-center justify-center p-6 sm:p-10 relative">
        <div className="w-full max-w-md relative">
          <div className="absolute -inset-1 rounded-3xl bg-gradient-to-r from-indigo-500/25 via-fuchsia-500/20 to-cyan-500/25 blur-xl opacity-70 pointer-events-none" />
          <div className="relative">{children}</div>
        </div>
      </div>
    </div>
  );
}
