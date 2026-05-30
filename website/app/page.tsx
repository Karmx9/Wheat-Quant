"use client";

import { useState, useEffect, useRef } from "react";

// ── Types ──────────────────────────────────────────────────────────────────
interface Signal {
  name: string;
  key: string;
  weight: number;
  value: number;
  source: string;
  description: string;
  color: string;
}

// ── Helpers ────────────────────────────────────────────────────────────────
function clamp(v: number, lo: number, hi: number) {
  return Math.max(lo, Math.min(hi, v));
}

function signalColor(v: number): string {
  if (v > 0.3) return "#22c55e";
  if (v < -0.3) return "#ef4444";
  return "#94a3b8";
}

function positionLabel(score: number): { label: string; color: string; bg: string } {
  if (score > 0.3) return { label: "LONG", color: "#22c55e", bg: "rgba(34,197,94,0.1)" };
  if (score < -0.3) return { label: "SHORT", color: "#ef4444", bg: "rgba(239,68,68,0.1)" };
  return { label: "NEUTRAL", color: "#94a3b8", bg: "rgba(148,163,184,0.1)" };
}

// ── Gauge SVG ──────────────────────────────────────────────────────────────
function Gauge({ value, size = 120 }: { value: number; size?: number }) {
  const pct = (clamp(value, -1, 1) + 1) / 2; // 0→1
  const angle = pct * 180 - 90; // -90° to +90°
  const r = size / 2 - 10;
  const cx = size / 2;
  const cy = size / 2 + 10;
  const col = signalColor(value);

  // Arc path
  function polarToXY(deg: number, radius: number) {
    const rad = ((deg - 90) * Math.PI) / 180;
    return { x: cx + radius * Math.cos(rad), y: cy + radius * Math.sin(rad) };
  }

  function arcPath(startDeg: number, endDeg: number, rad: number) {
    const s = polarToXY(startDeg, rad);
    const e = polarToXY(endDeg, rad);
    const large = endDeg - startDeg > 180 ? 1 : 0;
    return `M ${s.x} ${s.y} A ${rad} ${rad} 0 ${large} 1 ${e.x} ${e.y}`;
  }

  const needleLen = r - 8;
  const needleRad = ((angle - 90) * Math.PI) / 180;
  const nx = cx + needleLen * Math.cos(needleRad);
  const ny = cy + needleLen * Math.sin(needleRad);

  return (
    <svg width={size} height={size / 2 + 20} viewBox={`0 0 ${size} ${size / 2 + 20}`}>
      {/* Track */}
      <path d={arcPath(180, 360, r)} fill="none" stroke="#1e293b" strokeWidth={8} strokeLinecap="round" />
      {/* Bear zone */}
      <path d={arcPath(180, 240, r)} fill="none" stroke="rgba(239,68,68,0.4)" strokeWidth={8} strokeLinecap="round" />
      {/* Bull zone */}
      <path d={arcPath(300, 360, r)} fill="none" stroke="rgba(34,197,94,0.4)" strokeWidth={8} strokeLinecap="round" />
      {/* Value arc */}
      <path d={arcPath(180, 180 + pct * 180, r)} fill="none" stroke={col} strokeWidth={8} strokeLinecap="round" style={{ transition: "all 1.2s cubic-bezier(.34,1.2,.64,1)" }} />
      {/* Needle */}
      <line x1={cx} y1={cy} x2={nx} y2={ny} stroke={col} strokeWidth={2.5} strokeLinecap="round" style={{ transformOrigin: `${cx}px ${cy}px`, transition: "all 1.2s cubic-bezier(.34,1.2,.64,1)" }} />
      <circle cx={cx} cy={cy} r={4} fill={col} />
      {/* Labels */}
      <text x={14} y={size / 2 + 18} fill="#ef4444" fontSize={9} fontFamily="monospace">-1</text>
      <text x={cx - 4} y={16} fill="#94a3b8" fontSize={9} fontFamily="monospace">0</text>
      <text x={size - 18} y={size / 2 + 18} fill="#22c55e" fontSize={9} fontFamily="monospace">+1</text>
      {/* Value */}
      <text x={cx} y={size / 2 + 6} fill={col} fontSize={12} fontFamily="monospace" fontWeight="bold" textAnchor="middle">
        {value >= 0 ? "+" : ""}{value.toFixed(2)}
      </text>
    </svg>
  );
}

// ── Signal Card ────────────────────────────────────────────────────────────
function SignalCard({ signal, onClick, active }: { signal: Signal; onClick: () => void; active: boolean }) {
  const col = signalColor(signal.value);
  return (
    <div
      onClick={onClick}
      className="signal-card cursor-pointer rounded-xl p-5 border border-slate-800 bg-[#080d14] relative overflow-hidden"
      style={{ borderColor: active ? col : undefined, boxShadow: active ? `0 0 20px ${col}22` : undefined }}
    >
      <div className="scanline" />
      <div className="flex justify-between items-start mb-3">
        <div>
          <div className="text-xs font-mono text-slate-500 mb-1">{signal.source}</div>
          <div className="text-lg font-bold text-white">{signal.name}</div>
        </div>
        <div className="text-right">
          <div className="text-xs font-mono text-slate-500 mb-1">WEIGHT</div>
          <div className="text-2xl font-mono font-bold" style={{ color: "#eab308" }}>{signal.weight}%</div>
        </div>
      </div>
      <div className="flex justify-center my-2">
        <Gauge value={signal.value} size={130} />
      </div>
      <div className="mt-3">
        <div className="flex justify-between items-center mb-1">
          <span className="text-xs font-mono text-slate-500">SIGNAL STRENGTH</span>
          <span className="text-xs font-mono font-bold" style={{ color: col }}>
            {signal.value > 0.3 ? "BULLISH" : signal.value < -0.3 ? "BEARISH" : "NEUTRAL"}
          </span>
        </div>
        <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
          <div
            className="h-full rounded-full bar-fill"
            style={{
              width: `${Math.abs(signal.value) * 100}%`,
              background: col,
              marginLeft: signal.value < 0 ? "auto" : undefined,
            }}
          />
        </div>
      </div>
      {active && (
        <div className="mt-3 pt-3 border-t border-slate-800 text-xs text-slate-400 font-mono leading-relaxed">
          {signal.description}
        </div>
      )}
    </div>
  );
}

// ── Risk Bar ───────────────────────────────────────────────────────────────
function RiskBar({ label, pct, color, note }: { label: string; pct: number; color: string; note: string }) {
  return (
    <div className="flex items-center gap-3 group">
      <div className="w-28 text-xs font-mono text-slate-400 shrink-0">{label}</div>
      <div className="flex-1 h-2 rounded-full bg-slate-800 overflow-hidden">
        <div className="h-full rounded-full bar-fill" style={{ width: `${pct}%`, background: color }} />
      </div>
      <div className="w-12 text-right text-xs font-mono" style={{ color }}>{pct}%</div>
      <div className="hidden group-hover:block text-xs text-slate-500 font-mono absolute right-4">{note}</div>
    </div>
  );
}

// ── Stat chip ──────────────────────────────────────────────────────────────
function Stat({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <div className="rounded-lg border border-slate-800 bg-[#080d14] p-4 text-center">
      <div className="text-xs font-mono text-slate-500 mb-1">{label}</div>
      <div className="text-xl font-mono font-bold" style={{ color: color ?? "#eab308" }}>{value}</div>
    </div>
  );
}

// ── Main Page ──────────────────────────────────────────────────────────────
export default function Home() {
  const INITIAL_SIGNALS: Signal[] = [
    { name: "NDVI Satellite", key: "ndvi", weight: 35, value: 0.62, source: "SENTINEL-2 / MODIS", color: "#22c55e", description: "Cloud-masked vegetation index across 4 wheat regions (KS/OK, Black Sea, Punjab, W. Australia). Declining NDVI during heading stage = bullish. 156-week z-score window, tanh(z/2) normalised." },
    { name: "Weather / Drought", key: "weather", weight: 30, value: 0.41, source: "NOAA USDM + OPEN-METEO", color: "#f97316", description: "D2+ drought coverage in Kansas/Oklahoma (80% wt) + Black Sea SPEI proxy (20% wt). D2+ >30% area = strong bullish. Heading-stage bonus +0.20. Out-of-season discount 50%." },
    { name: "CFTC COT", key: "cot", weight: 25, value: 0.28, source: "CFTC COMMITMENT OF TRADERS", color: "#a78bfa", description: "0.70 × tanh(comm_z/1.5) − 0.30 × tanh(spec_z/1.5). Commercial net long = smart-money bullish. Spec crowding = contrarian bearish. 52-week rolling z-scores, T−1 day publication lag." },
    { name: "Google Trends", key: "trends", weight: 10, value: 0.18, source: "GOOGLE TRENDS — 5 IMPORTERS", color: "#38bdf8", description: "Import demand stress: Egypt (30%), Turkey (25%), Indonesia (20%), Nigeria (15%), Philippines (10%). Breadth filter: discount 40% if <3 countries elevated (z>1). T−3 day publication lag." },
  ];

  const [signals, setSignals] = useState<Signal[]>(INITIAL_SIGNALS);
  const [activeCard, setActiveCard] = useState<string | null>(null);
  const [composite, setComposite] = useState(0.0);
  const [drawdown, setDrawdown] = useState(0.05);
  const [live, setLive] = useState(false);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // compute composite from signals
  useEffect(() => {
    const totalW = signals.reduce((s, sg) => s + sg.weight, 0);
    const raw = signals.reduce((s, sg) => s + sg.value * sg.weight, 0) / totalW;
    const seasonal = 0.35; // May heading stage
    const score = clamp(raw + seasonal * 0.5, -1, 1);
    setComposite(parseFloat(score.toFixed(3)));
  }, [signals]);

  // random walk simulation
  const toggleLive = () => {
    if (live) {
      if (timerRef.current) clearInterval(timerRef.current);
      setLive(false);
    } else {
      timerRef.current = setInterval(() => {
        setSignals((prev) =>
          prev.map((s) => ({
            ...s,
            value: clamp(s.value + (Math.random() - 0.49) * 0.06, -1, 1),
          }))
        );
        setDrawdown((d) => clamp(d + (Math.random() - 0.51) * 0.005, 0, 0.18));
      }, 1800);
      setLive(true);
    }
  };

  useEffect(() => () => { if (timerRef.current) clearInterval(timerRef.current); }, []);

  const pos = positionLabel(composite);
  const sizeScalar = drawdown >= 0.15 ? 0 : drawdown >= 0.12 ? 0.25 : drawdown >= 0.08 ? 0.5 : 1.0;
  const confidence = signals.filter((s) => Math.sign(s.value) === Math.sign(composite)).length / signals.length;

  return (
    <main className="min-h-screen grid-bg text-slate-200">
      {/* ── NAVBAR ─────────────────────────────────────────────────────── */}
      <nav className="sticky top-0 z-50 border-b border-slate-800/60 bg-[#020408]/90 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-6 h-14 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <span className="text-2xl">🌾</span>
            <span className="font-mono font-bold text-white tracking-widest">WHEAT<span className="text-yellow-400">-QUANT</span></span>
            <span className="hidden sm:block text-xs font-mono text-slate-500 border border-slate-700 rounded px-2 py-0.5">v1.0</span>
          </div>
          <div className="flex items-center gap-4">
            <a href="#signals" className="text-xs font-mono text-slate-400 hover:text-yellow-400 transition-colors">SIGNALS</a>
            <a href="#logic" className="text-xs font-mono text-slate-400 hover:text-yellow-400 transition-colors">LOGIC</a>
            <a href="#risk" className="text-xs font-mono text-slate-400 hover:text-yellow-400 transition-colors">RISK</a>
            <a href="#stack" className="text-xs font-mono text-slate-400 hover:text-yellow-400 transition-colors">STACK</a>
            <button
              onClick={toggleLive}
              className={`flex items-center gap-2 text-xs font-mono px-3 py-1.5 rounded border transition-all ${
                live
                  ? "border-green-500 text-green-400 bg-green-500/10"
                  : "border-slate-700 text-slate-400 hover:border-yellow-500 hover:text-yellow-400"
              }`}
            >
              <span className={`w-1.5 h-1.5 rounded-full ${live ? "bg-green-400 animate-pulse" : "bg-slate-600"}`} />
              {live ? "LIVE SIM" : "SIMULATE"}
            </button>
          </div>
        </div>
      </nav>

      {/* ── HERO ───────────────────────────────────────────────────────── */}
      <section className="max-w-7xl mx-auto px-6 pt-20 pb-16">
        <div className="text-center mb-12">
          <div className="inline-flex items-center gap-2 border border-yellow-500/30 bg-yellow-500/5 rounded-full px-4 py-1.5 mb-6">
            <span className="w-1.5 h-1.5 rounded-full bg-yellow-400 animate-pulse" />
            <span className="text-xs font-mono text-yellow-400">INSTITUTIONAL ALTERNATIVE-DATA SYSTEM</span>
          </div>
          <h1 className="text-5xl sm:text-7xl font-black tracking-tight mb-4">
            <span className="gradient-text">WHEAT-QUANT</span>
          </h1>
          <p className="text-slate-400 text-lg max-w-2xl mx-auto font-mono">
            Multi-signal quantitative trading engine for WEAT ETF.<br />
            Satellite NDVI · Drought · COT Positioning · Import Demand
          </p>
        </div>

        {/* Live composite score card */}
        <div className="max-w-lg mx-auto rounded-2xl border border-slate-800 bg-[#080d14] p-8 relative overflow-hidden">
          <div className="scanline" />
          <div className="text-center mb-6">
            <div className="text-xs font-mono text-slate-500 mb-1 tracking-widest">COMPOSITE SIGNAL SCORE</div>
            <div
              className="text-7xl font-mono font-black tabular-nums"
              style={{ color: signalColor(composite), textShadow: `0 0 30px ${signalColor(composite)}80` }}
            >
              {composite >= 0 ? "+" : ""}{composite.toFixed(3)}
            </div>
          </div>
          <div className="flex justify-center mb-6">
            <div
              className="px-8 py-2 rounded-full text-lg font-mono font-bold border"
              style={{ color: pos.color, background: pos.bg, borderColor: `${pos.color}40` }}
            >
              ▸ {pos.label}
            </div>
          </div>
          <div className="grid grid-cols-3 gap-4 text-center border-t border-slate-800 pt-5">
            <div>
              <div className="text-xs font-mono text-slate-500">CONFIDENCE</div>
              <div className="text-lg font-mono font-bold text-yellow-400">{(confidence * 100).toFixed(0)}%</div>
            </div>
            <div>
              <div className="text-xs font-mono text-slate-500">SIZE SCALAR</div>
              <div className="text-lg font-mono font-bold" style={{ color: sizeScalar < 1 ? "#f97316" : "#22c55e" }}>{(sizeScalar * 100).toFixed(0)}%</div>
            </div>
            <div>
              <div className="text-xs font-mono text-slate-500">DRAWDOWN</div>
              <div className="text-lg font-mono font-bold" style={{ color: drawdown > 0.12 ? "#ef4444" : drawdown > 0.08 ? "#f97316" : "#94a3b8" }}>{(drawdown * 100).toFixed(1)}%</div>
            </div>
          </div>
        </div>
      </section>

      {/* ── SIGNAL STACK ──────────────────────────────────────────────── */}
      <section id="signals" className="max-w-7xl mx-auto px-6 py-16">
        <div className="flex items-center gap-4 mb-8">
          <div className="h-px flex-1 bg-gradient-to-r from-transparent to-yellow-500/30" />
          <h2 className="text-xs font-mono text-yellow-400 tracking-[0.3em]">SIGNAL STACK</h2>
          <div className="h-px flex-1 bg-gradient-to-l from-transparent to-yellow-500/30" />
        </div>
        <p className="text-center text-sm text-slate-500 font-mono mb-10">
          Click any card to expand methodology · {live ? "Signals updating every 1.8s" : "Hit SIMULATE to animate"}
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
          {signals.map((s) => (
            <SignalCard
              key={s.key}
              signal={s}
              active={activeCard === s.key}
              onClick={() => setActiveCard(activeCard === s.key ? null : s.key)}
            />
          ))}
        </div>

        {/* Weight bar */}
        <div className="mt-10 rounded-xl border border-slate-800 bg-[#080d14] p-6">
          <div className="text-xs font-mono text-slate-500 mb-4 tracking-widest">SIGNAL WEIGHT DISTRIBUTION</div>
          <div className="flex h-8 rounded-full overflow-hidden gap-0.5">
            {signals.map((s) => (
              <div
                key={s.key}
                className="flex items-center justify-center text-xs font-mono font-bold text-white transition-all duration-700"
                style={{ width: `${s.weight}%`, background: s.color + "cc" }}
              >
                {s.weight}%
              </div>
            ))}
          </div>
          <div className="flex mt-2 gap-0.5">
            {signals.map((s) => (
              <div key={s.key} className="text-center text-xs font-mono text-slate-500 overflow-hidden" style={{ width: `${s.weight}%` }}>
                {s.name.split(" ")[0]}
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── POSITION LOGIC ────────────────────────────────────────────── */}
      <section id="logic" className="max-w-7xl mx-auto px-6 py-16">
        <div className="flex items-center gap-4 mb-8">
          <div className="h-px flex-1 bg-gradient-to-r from-transparent to-yellow-500/30" />
          <h2 className="text-xs font-mono text-yellow-400 tracking-[0.3em]">POSITION LOGIC</h2>
          <div className="h-px flex-1 bg-gradient-to-l from-transparent to-yellow-500/30" />
        </div>

        {/* Formula */}
        <div className="rounded-xl border border-yellow-500/20 bg-yellow-500/5 p-6 mb-8 font-mono text-sm text-center">
          <div className="text-yellow-400/60 text-xs mb-2">COMPOSITE SCORE FORMULA</div>
          <div className="text-yellow-300">
            composite = Σ(signal<sub>i</sub> × weight<sub>i</sub>) / used_weight &nbsp;+&nbsp; 0.5 × seasonal
          </div>
          <div className="text-slate-500 text-xs mt-2">
            NDVI(35%) + Weather(30%) + COT(25%) + Trends(10%) · seasonal modifier ±0.5 not in weight sum
          </div>
        </div>

        {/* Flow */}
        <div className="grid grid-cols-1 md:grid-cols-5 gap-3 items-center">
          {[
            { label: "4 Signals", sub: "NDVI · Weather\nCOT · Trends", color: "#eab308" },
            { label: "→", sub: "", color: "#475569" },
            { label: "Composite\nScore", sub: "Weighted avg\n+ seasonal", color: "#a78bfa" },
            { label: "→", sub: "", color: "#475569" },
            { label: "Position", sub: ">+0.30 → LONG\n<-0.30 → SHORT\nelse NEUTRAL", color: "#22c55e" },
          ].map((node, i) =>
            node.label === "→" ? (
              <div key={i} className="text-3xl text-slate-600 text-center hidden md:block">→</div>
            ) : (
              <div key={i} className="rounded-xl border border-slate-800 bg-[#080d14] p-5 text-center">
                <div className="text-base font-mono font-bold whitespace-pre-line" style={{ color: node.color }}>{node.label}</div>
                <div className="text-xs font-mono text-slate-500 mt-2 whitespace-pre-line leading-relaxed">{node.sub}</div>
              </div>
            )
          )}
        </div>

        {/* Hysteresis */}
        <div className="mt-6 grid grid-cols-1 sm:grid-cols-3 gap-5">
          {[
            { title: "Hysteresis Band", body: "±0.05 around threshold. Direction must exceed threshold + band before flipping — prevents single-candle noise from triggering position changes.", icon: "⟺" },
            { title: "Dual Confirmation", body: "Proposed position must persist for 2 consecutive weekly readings before becoming confirmed. Resets streak counter on any direction change.", icon: "✓✓" },
            { title: "Minimum Gates", body: "≥3 of 4 signals must have valid data. Confidence ≥50% (signals agreeing on direction). If either fails → forced NEUTRAL.", icon: "🔒" },
          ].map((c) => (
            <div key={c.title} className="rounded-xl border border-slate-800 bg-[#080d14] p-5">
              <div className="text-2xl mb-2">{c.icon}</div>
              <div className="text-sm font-bold text-white mb-2">{c.title}</div>
              <div className="text-xs font-mono text-slate-400 leading-relaxed">{c.body}</div>
            </div>
          ))}
        </div>
      </section>

      {/* ── RISK FRAMEWORK ────────────────────────────────────────────── */}
      <section id="risk" className="max-w-7xl mx-auto px-6 py-16">
        <div className="flex items-center gap-4 mb-8">
          <div className="h-px flex-1 bg-gradient-to-r from-transparent to-yellow-500/30" />
          <h2 className="text-xs font-mono text-yellow-400 tracking-[0.3em]">RISK FRAMEWORK</h2>
          <div className="h-px flex-1 bg-gradient-to-l from-transparent to-yellow-500/30" />
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
          {/* Drawdown scalars */}
          <div className="rounded-xl border border-slate-800 bg-[#080d14] p-6">
            <div className="text-xs font-mono text-slate-500 mb-5 tracking-widest">DRAWDOWN SIZE SCALARS</div>
            <div className="space-y-4">
              <RiskBar label="< 8% DD" pct={100} color="#22c55e" note="Full size" />
              <RiskBar label="8–12% DD" pct={50} color="#f97316" note="50% size" />
              <RiskBar label="12–15% DD" pct={25} color="#ef4444" note="25% size" />
              <RiskBar label="> 15% DD" pct={0} color="#ef4444" note="HALT" />
            </div>
            <div className="mt-5 pt-5 border-t border-slate-800">
              <div className="text-xs font-mono text-slate-500 mb-3">CURRENT DRAWDOWN</div>
              <div className="h-3 rounded-full bg-slate-800 overflow-hidden">
                <div
                  className="h-full rounded-full bar-fill"
                  style={{
                    width: `${(drawdown / 0.20) * 100}%`,
                    background: drawdown > 0.12 ? "#ef4444" : drawdown > 0.08 ? "#f97316" : "#22c55e",
                  }}
                />
              </div>
              <div className="flex justify-between text-xs font-mono text-slate-500 mt-1">
                <span>0%</span><span style={{ color: drawdown > 0.12 ? "#ef4444" : "#94a3b8" }}>{(drawdown * 100).toFixed(1)}%</span><span>20%</span>
              </div>
            </div>
          </div>

          {/* Exit rules */}
          <div className="rounded-xl border border-slate-800 bg-[#080d14] p-6">
            <div className="text-xs font-mono text-slate-500 mb-5 tracking-widest">EXIT RULES (first triggered)</div>
            <div className="space-y-3">
              {[
                { rule: "Trailing Stop",   val: "−8% from peak NAV",  color: "#f97316" },
                { rule: "Hard Stop",       val: "−10% from entry",    color: "#ef4444" },
                { rule: "Time Stop",       val: "12 weeks max hold",  color: "#a78bfa" },
                { rule: "Signal Reversal", val: "Composite flips + confirmed",  color: "#38bdf8" },
                { rule: "200-SMA Break",   val: "Price below 200 SMA",color: "#94a3b8" },
              ].map((e) => (
                <div key={e.rule} className="flex items-center gap-3">
                  <div className="w-2 h-2 rounded-full shrink-0" style={{ background: e.color }} />
                  <div className="flex-1 text-sm font-mono text-white">{e.rule}</div>
                  <div className="text-xs font-mono text-slate-400">{e.val}</div>
                </div>
              ))}
            </div>
            <div className="mt-5 pt-5 border-t border-slate-800">
              <div className="text-xs font-mono text-slate-500 mb-3">POSITION SIZING METHOD</div>
              <div className="text-xs font-mono text-slate-300 leading-relaxed">
                Volatility targeting (12% annual) blended with quarter-Kelly (0.25×).<br />
                Max single position: <span className="text-yellow-400">20% of portfolio</span>.
              </div>
            </div>
          </div>
        </div>

        {/* Backtest targets */}
        <div className="mt-6 grid grid-cols-2 sm:grid-cols-4 gap-4">
          <Stat label="TARGET SHARPE"   value="> 1.20"  color="#22c55e" />
          <Stat label="MAX DRAWDOWN"    value="< 25%"   color="#f97316" />
          <Stat label="WIN RATE"        value="> 52%"   color="#eab308" />
          <Stat label="MIN TRADES (5Y)" value="40+"     color="#a78bfa" />
        </div>
      </section>

      {/* ── ANTI-LOOKAHEAD ────────────────────────────────────────────── */}
      <section className="max-w-7xl mx-auto px-6 py-10">
        <div className="rounded-xl border border-slate-700 bg-[#080d14] p-7 grid grid-cols-1 sm:grid-cols-4 gap-6">
          <div className="sm:col-span-1">
            <div className="text-xs font-mono text-yellow-400 tracking-widest mb-2">ANTI-LOOKAHEAD</div>
            <div className="text-sm font-mono text-slate-400 leading-relaxed">
              Every signal enforces its own data lag at query time. Fills always execute at next-bar open.
            </div>
          </div>
          {[
            { label: "COT",    lag: "T−1 day",   note: "Report release delay" },
            { label: "NDVI",   lag: "T−7 days",  note: "Prior-week composite" },
            { label: "TRENDS", lag: "T−3 days",  note: "Publication lag" },
          ].map((l) => (
            <div key={l.label} className="border-l border-slate-800 pl-6">
              <div className="text-xs font-mono text-slate-500 mb-1">{l.label}</div>
              <div className="text-xl font-mono font-bold text-yellow-400">{l.lag}</div>
              <div className="text-xs font-mono text-slate-500 mt-1">{l.note}</div>
            </div>
          ))}
        </div>
      </section>

      {/* ── TECH STACK ────────────────────────────────────────────────── */}
      <section id="stack" className="max-w-7xl mx-auto px-6 py-16">
        <div className="flex items-center gap-4 mb-8">
          <div className="h-px flex-1 bg-gradient-to-r from-transparent to-yellow-500/30" />
          <h2 className="text-xs font-mono text-yellow-400 tracking-[0.3em]">INFRASTRUCTURE</h2>
          <div className="h-px flex-1 bg-gradient-to-l from-transparent to-yellow-500/30" />
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4">
          {[
            { name: "DuckDB",       role: "Feature Store",      icon: "🦆", color: "#f97316" },
            { name: "Python 3.13",  role: "Runtime",            icon: "🐍", color: "#facc15" },
            { name: "Streamlit",    role: "5-Page Dashboard",   icon: "📊", color: "#38bdf8" },
            { name: "Sentinel-2",   role: "Satellite NDVI",     icon: "🛰️", color: "#22c55e" },
            { name: "Tastytrade",   role: "Live Broker",        icon: "📈", color: "#a78bfa" },
            { name: "schedule",     role: "ET-Based Cron",      icon: "⏱", color: "#94a3b8" },
          ].map((t) => (
            <div key={t.name} className="rounded-xl border border-slate-800 bg-[#080d14] p-4 text-center signal-card cursor-default">
              <div className="text-2xl mb-2">{t.icon}</div>
              <div className="text-sm font-mono font-bold text-white">{t.name}</div>
              <div className="text-xs font-mono mt-1" style={{ color: t.color }}>{t.role}</div>
            </div>
          ))}
        </div>

        {/* Schedule timeline */}
        <div className="mt-8 rounded-xl border border-slate-800 bg-[#080d14] p-6">
          <div className="text-xs font-mono text-slate-500 mb-5 tracking-widest">WEEKLY PIPELINE SCHEDULE (US EASTERN)</div>
          <div className="flex flex-wrap gap-3">
            {[
              { day: "MON",  time: "06:30", job: "Price ingest" },
              { day: "MON",  time: "09:00", job: "NDVI fetch" },
              { day: "MON",  time: "09:28", job: "Execute trades" },
              { day: "TUE",  time: "13:00", job: "Drought monitor" },
              { day: "WED",  time: "18:00", job: "Weather metrics" },
              { day: "FRI",  time: "16:30", job: "COT report" },
              { day: "SAT",  time: "02:00", job: "Google Trends" },
              { day: "SUN",  time: "18:00", job: "Signal compute" },
              { day: "SUN",  time: "19:00", job: "Risk check" },
              { day: "SUN",  time: "19:30", job: "Alert email" },
            ].map((j) => (
              <div key={j.day + j.time} className="flex items-center gap-2 border border-slate-800 rounded-lg px-3 py-2 bg-slate-900/40">
                <span className="text-xs font-mono text-yellow-400 font-bold w-7">{j.day}</span>
                <span className="text-xs font-mono text-slate-500">{j.time}</span>
                <span className="text-xs font-mono text-slate-300">{j.job}</span>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── FOOTER ────────────────────────────────────────────────────── */}
      <footer className="border-t border-slate-800 bg-[#020408]">
        <div className="max-w-7xl mx-auto px-6 py-10 flex flex-col sm:flex-row justify-between items-center gap-4">
          <div className="flex items-center gap-3">
            <span className="text-xl">🌾</span>
            <span className="font-mono text-sm text-slate-400">WHEAT-QUANT · Institutional Alternative-Data System</span>
          </div>
          <div className="flex items-center gap-6">
            <a href="https://github.com/Karmx9/Wheat-Quant" target="_blank" rel="noopener noreferrer"
               className="text-xs font-mono text-slate-500 hover:text-yellow-400 transition-colors flex items-center gap-1">
              <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 24 24">
                <path d="M12 0C5.37 0 0 5.37 0 12c0 5.3 3.44 9.8 8.21 11.39.6.11.82-.26.82-.58v-2.03c-3.34.73-4.04-1.61-4.04-1.61-.54-1.39-1.33-1.76-1.33-1.76-1.09-.74.08-.73.08-.73 1.2.08 1.84 1.24 1.84 1.24 1.07 1.83 2.8 1.3 3.49 1 .11-.78.42-1.3.76-1.6-2.67-.3-5.47-1.33-5.47-5.93 0-1.31.47-2.38 1.24-3.22-.13-.3-.54-1.52.12-3.18 0 0 1.01-.32 3.3 1.23a11.5 11.5 0 013-.4c1.02.005 2.04.14 3 .4 2.28-1.55 3.29-1.23 3.29-1.23.66 1.66.25 2.88.12 3.18.77.84 1.24 1.91 1.24 3.22 0 4.61-2.81 5.63-5.48 5.92.43.37.81 1.1.81 2.22v3.29c0 .32.22.7.83.58C20.57 21.8 24 17.3 24 12c0-6.63-5.37-12-12-12z"/>
              </svg>
              GitHub
            </a>
            <span className="text-xs font-mono text-slate-600">WEAT ETF · CBOT ZW=F · Python 3.13</span>
          </div>
        </div>
      </footer>
    </main>
  );
}
