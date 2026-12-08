"use client";

import { useMemo, useRef, useState } from "react";
import { Diamond, Flame, Shield, Swords } from "lucide-react";

import { formatTimestampMs, type ChartPoint } from "@/lib/review-snapshot";
import type { AnalyticsHighlight } from "@/types/api";

export type ChartMode = "winProb" | "contribution";

interface WinProbChartProps {
  series: ChartPoint[];
  highlights: AnalyticsHighlight[];
  durationSec: number;
  selectedTimeMs: number;
  selectedEventId: string | null;
  currentWinProb: number;
  currentContribution: number;
  onSelectTime: (timestampMs: number, eventId?: string | null) => void;
}

const SVG_W = 820;
const SVG_H = 290;
const PAD_L = 18;
const PAD_R = 54;
const PAD_T = 24;
const PAD_B = 34;
const PLOT_W = SVG_W - PAD_L - PAD_R;
const PLOT_H = SVG_H - PAD_T - PAD_B;

function EventKindIcon({ kind, className }: { kind: string; className?: string }) {
  if (kind === "ELITE_MONSTER_KILL") return <Diamond className={className} />;
  if (kind === "BUILDING_KILL") return <Shield className={className} />;
  if (kind === "CHAMPION_KILL") return <Swords className={className} />;
  return <Flame className={className} />;
}

export function WinProbChart({
  series,
  highlights,
  durationSec,
  selectedTimeMs,
  selectedEventId,
  currentWinProb,
  currentContribution,
  onSelectTime,
}: WinProbChartProps) {
  const [mode, setMode] = useState<ChartMode>("winProb");
  const svgRef = useRef<SVGSVGElement | null>(null);

  const durationMs = Math.max(
    durationSec * 1000,
    series[series.length - 1]?.timestampMs ?? 60_000,
    60_000,
  );

  const yDomain = useMemo(() => {
    if (mode === "winProb") {
      return { min: 0, max: 100, mid: 50 };
    }
    const maxAbs = Math.max(
      20,
      ...series.map((p) => Math.abs(p.focusImpactCumulative)),
    );
    const bound = Math.ceil(maxAbs / 10) * 10;
    return { min: -bound, max: bound, mid: 0 };
  }, [mode, series]);

  const xOf = (tsMs: number) =>
    PAD_L + Math.max(0, Math.min(1, tsMs / durationMs)) * PLOT_W;

  const yOf = (val: number) => {
    const ratio = (val - yDomain.min) / (yDomain.max - yDomain.min);
    return PAD_T + (1 - Math.max(0, Math.min(1, ratio))) * PLOT_H;
  };

  const midY = yOf(yDomain.mid);

  const { linePath, areaPath } = useMemo(() => {
    if (series.length === 0) return { linePath: "", areaPath: "" };
    const coords = series.map((pt) => {
      const val = mode === "winProb" ? pt.focusWinProb : pt.focusImpactCumulative;
      return { x: xOf(pt.timestampMs), y: yOf(val) };
    });
    const line = coords
      .map((c, idx) => `${idx === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`)
      .join(" ");
    const first = coords[0]!;
    const last = coords[coords.length - 1]!;
    const area = `${line} L${last.x.toFixed(1)},${midY.toFixed(1)} L${first.x.toFixed(1)},${midY.toFixed(1)} Z`;
    return { linePath: line, areaPath: area };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [series, mode, durationMs, yDomain.min, yDomain.max]);

  const xTicks = useMemo(() => {
    const totalMin = Math.floor(durationMs / 60_000);
    const step = totalMin > 30 ? 5 : totalMin > 15 ? 3 : 2;
    const ticks: number[] = [];
    for (let m = step; m <= totalMin; m += step) {
      ticks.push(m);
    }
    return ticks;
  }, [durationMs]);

  const highlightNodes = useMemo(() => {
    return highlights.map((h) => {
      const matchedPt = series.find((p) => p.id === h.pointId);
      const val =
        mode === "winProb"
          ? (matchedPt?.focusWinProb ?? h.focusWinProb)
          : (matchedPt?.focusImpactCumulative ?? h.probDelta);
      return {
        highlight: h,
        x: xOf(h.timestampMs),
        y: yOf(val),
        positive: h.probDelta >= 0,
      };
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [highlights, series, mode, durationMs, yDomain.min, yDomain.max]);

  const activeX = xOf(selectedTimeMs);
  const activeY = yOf(mode === "winProb" ? currentWinProb : currentContribution);

  function handlePointer(e: React.PointerEvent<SVGSVGElement>) {
    if (!svgRef.current) return;
    const rect = svgRef.current.getBoundingClientRect();
    const relX = ((e.clientX - rect.left) / rect.width) * SVG_W;
    const clampedPlotX = Math.max(PAD_L, Math.min(PAD_L + PLOT_W, relX));
    const ratio = (clampedPlotX - PAD_L) / PLOT_W;
    const targetMs = Math.round(ratio * durationMs);
    onSelectTime(targetMs, null);
  }

  return (
    <div className="flex flex-col rounded-2xl border border-zinc-800/90 bg-[#101316] p-4 sm:p-5">
      {/* Top Bar: Readout box + Mode Toggle */}
      <div className="mb-2 flex flex-wrap items-start justify-between gap-3">
        <div className="rounded-xl border border-zinc-800 bg-[#15191d] px-4 py-2.5 text-xs">
          <div className="font-medium text-zinc-200">
            {mode === "winProb" ? (
              <>
                Win Probability:{" "}
                <span
                  className={
                    currentWinProb >= 50
                      ? "font-semibold text-emerald-400"
                      : "font-semibold text-rose-400"
                  }
                >
                  {currentWinProb.toFixed(1)}%
                </span>
              </>
            ) : (
              <>
                Your Contribution:{" "}
                <span
                  className={
                    currentContribution >= 0
                      ? "font-semibold text-emerald-400"
                      : "font-semibold text-rose-400"
                  }
                >
                  {currentContribution >= 0 ? "+" : ""}
                  {currentContribution.toFixed(1)}%
                </span>
              </>
            )}
          </div>
          <div className="mt-1 text-zinc-400">
            Time:{" "}
            <span className="font-mono font-medium text-zinc-200">
              {formatTimestampMs(selectedTimeMs)}
            </span>
          </div>
        </div>

        <div className="inline-flex rounded-lg border border-zinc-800 bg-[#14181c] p-0.5 text-xs">
          <button
            type="button"
            onClick={() => setMode("winProb")}
            className={`rounded-md px-3 py-1.5 font-medium transition ${
              mode === "winProb"
                ? "bg-zinc-800 text-zinc-100 shadow-sm"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            Win Probability
          </button>
          <button
            type="button"
            onClick={() => setMode("contribution")}
            className={`rounded-md px-3 py-1.5 font-medium transition ${
              mode === "contribution"
                ? "bg-zinc-800 text-zinc-100 shadow-sm"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            Your Contribution
          </button>
        </div>
      </div>

      {/* Interactive Dual-Color SVG Chart */}
      {series.length <= 1 ? (
        <div className="flex h-[240px] flex-col items-center justify-center rounded-lg border border-dashed border-[#262D35] bg-[#0B0E11] px-6 text-center">
          <p className="text-sm font-medium text-[#ECEFF4]">
            Chưa có dữ liệu Timeline để vẽ đồ thị cho trận này.
          </p>
          <p className="mt-1.5 max-w-md text-xs text-[#8A94A6]">
            Endpoint <code className="text-[#E2C078]">/matches/&#123;matchId&#125;/review</code> cần{" "}
            <code className="text-[#E2C078]">RIOT_API_KEY</code> hợp lệ trong backend{" "}
            <code className="text-[#D8DEE9]">.env</code> để tự động lazy-fetch timeline ở lần mở đầu tiên.
          </p>
        </div>
      ) : (
        <div className="relative w-full select-none">
        <svg
          ref={svgRef}
          viewBox={`0 0 ${SVG_W} ${SVG_H}`}
          className="h-auto w-full cursor-crosshair overflow-visible"
          onPointerDown={handlePointer}
          onPointerMove={(e) => {
            if (e.buttons === 1) handlePointer(e);
          }}
        >
          <defs>
            <linearGradient id="winProbAboveGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#2ee5a5" stopOpacity="0.34" />
              <stop offset="100%" stopColor="#2ee5a5" stopOpacity="0.02" />
            </linearGradient>
            <linearGradient id="winProbBelowGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#f43f5e" stopOpacity="0.02" />
              <stop offset="100%" stopColor="#f43f5e" stopOpacity="0.32" />
            </linearGradient>
            <clipPath id="clipAboveMid">
              <rect x={PAD_L} y={0} width={PLOT_W} height={midY} />
            </clipPath>
            <clipPath id="clipBelowMid">
              <rect x={PAD_L} y={midY} width={PLOT_W} height={SVG_H - midY} />
            </clipPath>
            <filter id="glowMint" x="-50%" y="-50%" width="200%" height="200%">
              <feGaussianBlur stdDeviation="4" result="blur" />
              <feMerge>
                <feMergeNode in="blur" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>

          {/* Dashed 50% / 0% baseline */}
          <line
            x1={PAD_L}
            x2={PAD_L + PLOT_W}
            y1={midY}
            y2={midY}
            stroke="#52525b"
            strokeWidth="1"
            strokeDasharray="3 4"
          />

          {/* Y-axis labels on right */}
          {[
            { label: mode === "winProb" ? "100%" : `+${yDomain.max}%`, y: yOf(yDomain.max) },
            { label: mode === "winProb" ? "50%" : "0%", y: midY },
            { label: mode === "winProb" ? "0%" : `${yDomain.min}%`, y: yOf(yDomain.min) },
          ].map((tick) => (
            <text
              key={tick.label}
              x={PAD_L + PLOT_W + 10}
              y={tick.y + 4}
              fill="#a1a1aa"
              fontSize="11"
              fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
            >
              {tick.label}
            </text>
          ))}

          {/* X-axis minute ticks */}
          {xTicks.map((m) => (
            <text
              key={m}
              x={xOf(m * 60_000)}
              y={SVG_H - 8}
              textAnchor="middle"
              fill="#a1a1aa"
              fontSize="11"
              fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
            >
              {`${m.toString().padStart(2, "0")}:00`}
            </text>
          ))}

          {/* Above-baseline mint area & line */}
          {areaPath && (
            <path d={areaPath} fill="url(#winProbAboveGrad)" clipPath="url(#clipAboveMid)" />
          )}
          {linePath && (
            <path
              d={linePath}
              fill="none"
              stroke="#2ee5a5"
              strokeWidth="2"
              strokeLinejoin="round"
              clipPath="url(#clipAboveMid)"
            />
          )}

          {/* Below-baseline rose area & line */}
          {areaPath && (
            <path d={areaPath} fill="url(#winProbBelowGrad)" clipPath="url(#clipBelowMid)" />
          )}
          {linePath && (
            <path
              d={linePath}
              fill="none"
              stroke="#f43f5e"
              strokeWidth="2"
              strokeLinejoin="round"
              clipPath="url(#clipBelowMid)"
            />
          )}

          {/* Active vertical scrubber line */}
          <line
            x1={activeX}
            x2={activeX}
            y1={PAD_T}
            y2={PAD_T + PLOT_H}
            stroke="#e4e4e7"
            strokeOpacity="0.35"
            strokeWidth="1"
            strokeDasharray="2 3"
          />
          <circle
            cx={activeX}
            cy={activeY}
            r="4.5"
            fill={currentWinProb >= 50 ? "#2ee5a5" : "#f43f5e"}
            stroke="#090d10"
            strokeWidth="2"
          />

          {/* Highlight markers on curve */}
          {highlightNodes.map(({ highlight, x, y, positive }) => {
            const isSelected =
              selectedEventId === highlight.pointId ||
              Math.abs(selectedTimeMs - highlight.timestampMs) < 1500;
            const strokeColor = positive ? "#2ee5a5" : "#f43f5e";
            return (
              <g
                key={highlight.pointId}
                className="cursor-pointer"
                onClick={(ev) => {
                  ev.stopPropagation();
                  onSelectTime(highlight.timestampMs, highlight.pointId);
                }}
              >
                {isSelected && (
                  <circle
                    cx={x}
                    cy={y}
                    r="16"
                    fill={strokeColor}
                    fillOpacity="0.22"
                    filter="url(#glowMint)"
                  />
                )}
                <circle
                  cx={x}
                  cy={y}
                  r={isSelected ? "11" : "9.5"}
                  fill="#101418"
                  stroke={strokeColor}
                  strokeWidth={isSelected ? "2.2" : "1.6"}
                />
                <circle cx={x} cy={y} r="3.2" fill={strokeColor} />
              </g>
            );
          })}
        </svg>
        </div>
      )}

      {/* 5 Highlight Cards Row */}
      {highlights.length > 0 && (
        <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
          {highlights.slice(0, 5).map((h) => {
            const positive = h.probDelta >= 0;
            const isActive =
              selectedEventId === h.pointId ||
              Math.abs(selectedTimeMs - h.timestampMs) < 1500;
            return (
              <button
                key={h.pointId}
                type="button"
                onClick={() => onSelectTime(h.timestampMs, h.pointId)}
                className={`flex flex-col items-center justify-center rounded-xl border px-3 py-3 text-center transition ${
                  isActive
                    ? positive
                      ? "border-emerald-400/60 bg-emerald-500/10"
                      : "border-rose-400/60 bg-rose-500/10"
                    : "border-zinc-800/90 bg-[#14181c] hover:border-zinc-700 hover:bg-[#191e23]"
                }`}
              >
                <div className="flex items-center gap-1.5 text-xs font-semibold text-zinc-100">
                  <span
                    className={`flex h-5 w-5 items-center justify-center rounded-full border ${
                      positive
                        ? "border-emerald-400/60 bg-emerald-500/15 text-emerald-300"
                        : "border-rose-400/60 bg-rose-500/15 text-rose-300"
                    }`}
                  >
                    <EventKindIcon kind={h.kind} className="h-3 w-3" />
                  </span>
                  <span className="truncate">{h.label}</span>
                </div>
                <div
                  className={`mt-1.5 font-mono text-xs font-semibold ${
                    positive ? "text-emerald-400" : "text-rose-400"
                  }`}
                >
                  {positive ? "+" : ""}
                  {h.probDelta.toFixed(1)}%
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
