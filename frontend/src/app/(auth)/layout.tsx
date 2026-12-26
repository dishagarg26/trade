import { TrendingUp, ShieldCheck, BarChart2, Brain } from "lucide-react";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-screen grid lg:grid-cols-2 bg-canvas">
      {/* Left branding panel */}
      <div className="hidden lg:flex flex-col justify-between p-10 bg-surface border-r border-border relative overflow-hidden">
        <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_top_left,_rgba(79,110,247,0.16),_transparent_60%)] pointer-events-none" />
        <div className="relative z-10 flex items-center gap-3">
          <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-accent to-indigo-400 flex items-center justify-center text-white">
            <TrendingUp className="h-5 w-5" />
          </div>
          <div>
            <div className="text-lg font-bold tracking-tight">EdgeLedger</div>
            <div className="text-xs text-muted">Precision Trading Journal & Quant Analytics</div>
          </div>
        </div>

        <div className="relative z-10 space-y-6 max-w-md">
          <h1 className="text-3xl font-bold tracking-tight leading-tight">
            Turn every execution into a measurable statistical edge.
          </h1>
          <p className="text-sm text-muted leading-relaxed">
            Built for active equities, futures, forex, options, crypto, and NSE/BSE traders.
            Decimal-safe trade reconstruction, honest broker sync, anti-look-ahead backtesting,
            and grounded AI reviews.
          </p>
          <div className="grid gap-3 pt-2">
            {[
              { icon: BarChart2, text: "16 interactive analytics reports, heatmaps & R-multiple tracking" },
              { icon: Brain, text: "Grounded AI assistant & psychology-to-P&L correlation" },
              { icon: ShieldCheck, text: "Strict user data isolation & encrypted read-only broker keys" },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <div key={item.text} className="flex items-center gap-3 text-xs text-foreground/90">
                  <div className="h-7 w-7 rounded-lg bg-accent/15 text-accent flex items-center justify-center shrink-0">
                    <Icon className="h-3.5 w-3.5" />
                  </div>
                  <span>{item.text}</span>
                </div>
              );
            })}
          </div>
        </div>

        <div className="relative z-10 text-[11px] text-muted">
          EdgeLedger Platform · Real database analytics · Zero fabricated returns
        </div>
      </div>

      {/* Right form panel */}
      <div className="flex items-center justify-center p-6 sm:p-10">
        <div className="w-full max-w-md">{children}</div>
      </div>
    </div>
  );
}
