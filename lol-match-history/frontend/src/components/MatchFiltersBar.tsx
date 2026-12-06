"use client";

import { useMemo } from "react";
import { Filter, RotateCcw } from "lucide-react";

import { QUEUE_OPTIONS } from "@/lib/lol-constants";
import type { MatchSummaryStats, StaticChampion } from "@/types/api";

interface MatchFiltersBarProps {
  queueId: number | null;
  championId: number | null;
  limit: number;
  champions: Record<string, StaticChampion>;
  summary: MatchSummaryStats | null;
  loading: boolean;
  onQueueChange: (queueId: number | null) => void;
  onChampionChange: (championId: number | null) => void;
  onLimitChange: (limit: number) => void;
  onReset: () => void;
}

export function MatchFiltersBar({
  queueId,
  championId,
  limit,
  champions,
  summary,
  loading,
  onQueueChange,
  onChampionChange,
  onLimitChange,
  onReset,
}: MatchFiltersBarProps) {
  const sortedChampions = useMemo(() => {
    return Object.values(champions).sort((a, b) => a.name.localeCompare(b.name, "vi"));
  }, [champions]);

  const hasFilters = queueId !== null || championId !== null;

  return (
    <section className="rounded-lg border border-[#232A31] bg-[#111519] p-4 sm:px-5">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        {/* Filters */}
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="inline-flex items-center gap-1.5 text-xs font-medium text-[#9BA5B4]">
            <Filter className="h-3.5 w-3.5 text-[#8A94A6]" />
            Bộ lọc
          </span>

          <select
            aria-label="Lọc theo chế độ chơi (queueId)"
            value={queueId === null ? "" : String(queueId)}
            onChange={(e) => {
              const val = e.target.value;
              onQueueChange(val ? Number.parseInt(val, 10) : null);
            }}
            disabled={loading}
            className="h-9 rounded-md border border-[#262D35] bg-[#0B0E11] px-3 text-xs font-medium text-[#ECEFF4] outline-none focus:border-[#E2C078] disabled:opacity-60"
          >
            <option value="">Tất cả chế độ</option>
            {QUEUE_OPTIONS.map((q) => (
              <option key={q.id} value={q.id}>
                {q.label}
              </option>
            ))}
          </select>

          <select
            aria-label="Lọc theo tướng (championId)"
            value={championId === null ? "" : String(championId)}
            onChange={(e) => {
              const val = e.target.value;
              onChampionChange(val ? Number.parseInt(val, 10) : null);
            }}
            disabled={loading}
            className="h-9 max-w-[220px] rounded-md border border-[#262D35] bg-[#0B0E11] px-3 text-xs font-medium text-[#ECEFF4] outline-none focus:border-[#E2C078] disabled:opacity-60"
          >
            <option value="">Tất cả tướng</option>
            {sortedChampions.map((champ) => (
              <option key={champ.id} value={champ.id}>
                {champ.name}
              </option>
            ))}
          </select>

          <select
            aria-label="Số trận mỗi trang"
            value={String(limit)}
            onChange={(e) => onLimitChange(Number.parseInt(e.target.value, 10))}
            disabled={loading}
            className="h-9 rounded-md border border-[#262D35] bg-[#0B0E11] px-3 text-xs font-medium text-[#ECEFF4] outline-none focus:border-[#E2C078] disabled:opacity-60"
          >
            <option value="5">5 trận / trang</option>
            <option value="10">10 trận / trang</option>
            <option value="20">20 trận / trang</option>
          </select>

          {hasFilters && (
            <button
              type="button"
              onClick={onReset}
              disabled={loading}
              className="inline-flex h-9 items-center gap-1.5 rounded-md border border-[#262D35] bg-[#171C21] px-2.5 text-xs font-medium text-[#D8DEE9] transition hover:border-[#3A4450] disabled:opacity-50"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Xóa lọc
            </button>
          )}
        </div>

        {/* Summary Metrics from backend */}
        {summary && (
          <div className="flex flex-wrap items-center gap-4 border-t border-[#232A31] pt-3 text-xs lg:border-t-0 lg:pt-0">
            <div>
              <span className="text-[#8A94A6]">Số trận: </span>
              <strong className="font-mono text-[#ECEFF4]">{summary.games}</strong>
              <span className="ml-1.5 font-mono text-[#2EE5A5]">{summary.wins}W</span>
              <span className="mx-0.5 text-[#556070]">/</span>
              <span className="font-mono text-[#F43F5E]">{summary.losses}L</span>
            </div>
            <div>
              <span className="text-[#8A94A6]">Tỉ lệ thắng: </span>
              <strong
                className={`font-mono ${
                  summary.winRate >= 50 ? "text-[#2EE5A5]" : "text-[#F43F5E]"
                }`}
              >
                {summary.winRate.toFixed(1)}%
              </strong>
            </div>
            <div>
              <span className="text-[#8A94A6]">KDA TB: </span>
              <strong className="font-mono text-[#E2C078]">
                {summary.avgKda.toFixed(2)}
              </strong>
            </div>
            <div>
              <span className="text-[#8A94A6]">CS/phút: </span>
              <strong className="font-mono text-[#ECEFF4]">
                {summary.avgCsPerMin.toFixed(2)}
              </strong>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
