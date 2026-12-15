"use client";

import { Scale } from "lucide-react";

import { formatRole } from "@/lib/lol-constants";
import type { StaticCatalogResponse } from "@/types/api";

export interface LaneMatchupItem {
  position: string;
  blueChampionId: number;
  redChampionId: number;
  blueWinRate: number;
  games: number;
}

interface LaneMatchupsPanelProps {
  matchups: LaneMatchupItem[];
  initialBlueWinRate: number;
  catalog: StaticCatalogResponse | null;
}

export function LaneMatchupsPanel({
  matchups,
  initialBlueWinRate,
  catalog,
}: LaneMatchupsPanelProps) {
  if (!matchups.length) {
    return null;
  }

  return (
    <section className="rounded-2xl border border-zinc-800/90 bg-[#101316] p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Scale className="h-4 w-4 text-sky-400" />
          <h2 className="text-sm font-semibold text-zinc-100">
            Phân tích 5 kèo đi đường đầu trận (Bayesian Prior)
          </h2>
        </div>
        <span className="text-xs text-zinc-400">
          Tỉ lệ thắng khởi điểm Đội Xanh:{" "}
          <strong
            className={
              initialBlueWinRate >= 50 ? "text-sky-300" : "text-rose-300"
            }
          >
            {initialBlueWinRate.toFixed(1)}%
          </strong>
        </span>
      </div>

      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
        {matchups.map((m) => {
          const blueChamp = catalog?.champions[String(m.blueChampionId)];
          const redChamp = catalog?.champions[String(m.redChampionId)];
          const blueWr = Math.max(0, Math.min(100, m.blueWinRate));
          const redWr = Math.max(0, 100 - blueWr);
          const blueFavored = blueWr >= 50;

          return (
            <div
              key={m.position}
              className="rounded-xl border border-zinc-800/80 bg-[#0B0E11] px-3 py-2.5"
            >
              <div className="mb-2 flex items-center justify-between text-[11px]">
                <span className="font-semibold uppercase tracking-wide text-zinc-300">
                  {formatRole(m.position)}
                </span>
                <span className="font-mono text-[10px] text-zinc-500">
                  {m.games > 0 ? `${m.games} trận` : "Prior 50%"}
                </span>
              </div>

              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 min-w-0">
                  <div className="h-8 w-8 shrink-0 overflow-hidden rounded-full border border-sky-500/50 bg-zinc-950">
                    {blueChamp?.imageUrl ? (
                      <img
                        src={blueChamp.imageUrl}
                        alt={blueChamp.name}
                        title={blueChamp.name}
                        width={32}
                        height={32}
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <span className="flex h-full w-full items-center justify-center text-[9px] text-zinc-400">
                        #{m.blueChampionId}
                      </span>
                    )}
                  </div>
                  <span
                    className={`font-mono text-xs font-bold ${
                      blueFavored ? "text-sky-300" : "text-zinc-400"
                    }`}
                  >
                    {blueWr.toFixed(1)}%
                  </span>
                </div>

                <span className="text-[10px] font-semibold text-zinc-600">
                  vs
                </span>

                <div className="flex items-center gap-1.5 min-w-0">
                  <span
                    className={`font-mono text-xs font-bold ${
                      !blueFavored ? "text-rose-300" : "text-zinc-400"
                    }`}
                  >
                    {redWr.toFixed(1)}%
                  </span>
                  <div className="h-8 w-8 shrink-0 overflow-hidden rounded-full border border-rose-500/50 bg-zinc-950">
                    {redChamp?.imageUrl ? (
                      <img
                        src={redChamp.imageUrl}
                        alt={redChamp.name}
                        title={redChamp.name}
                        width={32}
                        height={32}
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <span className="flex h-full w-full items-center justify-center text-[9px] text-zinc-400">
                        #{m.redChampionId}
                      </span>
                    )}
                  </div>
                </div>
              </div>

              {/* Dual progress bar */}
              <div className="mt-2 flex h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
                <div
                  className="bg-sky-400/90 transition-all"
                  style={{ width: `${blueWr}%` }}
                />
                <div
                  className="bg-rose-400/90 transition-all"
                  style={{ width: `${redWr}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
