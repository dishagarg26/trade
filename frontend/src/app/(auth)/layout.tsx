import { TrendingUp, ShieldCheck, BarChart2, Brain, Activity, Plug } from "lucide-react";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-screen grid lg:grid-cols-2 bg-canvas">
      {/* Left institutional branding panel */}
      <div className="hidden lg:flex flex-col justify-between p-10 bg-[#0D1420] border-r border-[#293548] text-[#F1F5F9]">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-[10px] bg-[#00D9C0] flex items-center justify-center text-[#06211E]">
            <TrendingUp className="h-5 w-5 stroke-[2.25]" />
          </div>
          <div>
            <div className="text-lg font-bold tracking-tight text-[#F1F5F9]">EdgeLedger</div>
            <div className="text-xs text-[#94A3B8]">Precision Trading Journal &amp; Quant Analytics</div>
          </div>
        </div>

        <div className="space-y-6 max-w-md">
          <div className="inline-flex items-center gap-2 rounded-md border border-[#00D9C0]/30 bg-[#00D9C0]/10 px-2.5 py-1 text-[11px] font-medium text-[#00D9C0]">
            Multi-Asset · Live MT5 Bridge v4.0 · Grounded Analytics
          </div>
          <h1 className="text-3xl font-bold tracking-tight leading-tight text-[#F1F5F9]">
            Turn every execution into a{" "}
            <span className="text-[#00D9C0]">measurable edge.</span>
          </h1>
          <p className="text-sm text-[#94A3B8] leading-relaxed">
            Built for active forex, futures, stocks, options, crypto, and NSE/BSE traders.
            Decimal-safe trade reconstruction, real-time broker sync, anti-look-ahead backtesting,
            and structured progress tracking.
          </p>

          <div className="grid grid-cols-3 gap-2.5 pt-1">
            <div className="rounded-[10px] border border-[#293548] bg-[#111B28] p-3">
              <BarChart2 className="h-4 w-4 text-[#00D9C0] mb-1.5" />
              <div className="text-xs font-semibold text-[#F1F5F9]">16+ Reports</div>
              <div className="text-[10px] text-[#94A3B8]">Heatmaps &amp; R</div>
            </div>
            <div className="rounded-[10px] border border-[#293548] bg-[#111B28] p-3">
              <Plug className="h-4 w-4 text-[#22C55E] mb-1.5" />
              <div className="text-xs font-semibold text-[#F1F5F9]">Live Bridge</div>
              <div className="text-[10px] text-[#94A3B8]">MT5 · Binance</div>
            </div>
            <div className="rounded-[10px] border border-[#293548] bg-[#111B28] p-3">
              <Activity className="h-4 w-4 text-[#F59E0B] mb-1.5" />
              <div className="text-xs font-semibold text-[#F1F5F9]">Live Market</div>
              <div className="text-[10px] text-[#94A3B8]">Real-time WS</div>
            </div>
          </div>

          <div className="grid gap-2.5 pt-1">
            {[
              { icon: Brain, text: "Grounded AI assistant & psychology-to-P&L correlation" },
              { icon: ShieldCheck, text: "Strict user isolation & encrypted read-only broker keys" },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <div key={item.text} className="flex items-center gap-3 text-xs text-[#94A3B8]">
                  <div className="h-7 w-7 rounded-lg border border-[#293548] bg-[#111B28] text-[#00D9C0] flex items-center justify-center shrink-0">
                    <Icon className="h-3.5 w-3.5" />
                  </div>
                  <span>{item.text}</span>
                </div>
              );
            })}
          </div>
        </div>

        <div className="text-[11px] text-[#94A3B8]">
          EdgeLedger Platform · Real database analytics · Zero fabricated returns
        </div>
      </div>

      {/* Right form panel */}
      <div className="flex items-center justify-center p-6 sm:p-10 bg-canvas">
        <div className="w-full max-w-md">{children}</div>
      </div>
    </div>
  );
}
