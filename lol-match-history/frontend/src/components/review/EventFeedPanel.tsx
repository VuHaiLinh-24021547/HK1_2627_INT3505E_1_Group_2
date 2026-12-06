"use client";

import { useEffect, useMemo, useRef } from "react";
import { Diamond, Shield, Swords } from "lucide-react";

import { formatTimestampMs } from "@/lib/review-snapshot";
import type {
  AnalyticsEventPoint,
  StaticCatalogResponse,
} from "@/types/api";

interface EventFeedPanelProps {
  events: AnalyticsEventPoint[];
  durationSec: number;
  focusTeamId: number;
  selectedTimeMs: number;
  selectedEventId: string | null;
  catalog: StaticCatalogResponse | null;
  onSelectTime: (timestampMs: number, eventId?: string | null) => void;
}

type FeedRow =
  | { kind: "minute"; id: string; timestampMs: number; label: string }
  | { kind: "event"; id: string; timestampMs: number; event: AnalyticsEventPoint };

export function EventFeedPanel({
  events,
  durationSec,
  focusTeamId,
  selectedTimeMs,
  selectedEventId,
  catalog,
  onSelectTime,
}: EventFeedPanelProps) {
  const listRef = useRef<HTMLDivElement | null>(null);
  const rowRefs = useRef<Map<string, HTMLButtonElement>>(new Map());

  const rows = useMemo<FeedRow[]>(() => {
    const totalMinutes = Math.max(1, Math.floor(durationSec / 60));
    const items: FeedRow[] = [];

    for (let m = 0; m <= totalMinutes; m += 1) {
      items.push({
        kind: "minute",
        id: `m-${m}`,
        timestampMs: m * 60_000,
        label: `${m.toString().padStart(2, "0")}:00`,
      });
    }

    for (const ev of events) {
      items.push({
        kind: "event",
        id: ev.id,
        timestampMs: ev.timestampMs,
        event: ev,
      });
    }

    items.sort((a, b) => {
      if (a.timestampMs !== b.timestampMs) return a.timestampMs - b.timestampMs;
      return a.kind === "minute" ? -1 : 1;
    });

    return items;
  }, [events, durationSec]);

  const focusedRowId = useMemo(() => {
    if (selectedEventId) {
      const exact = rows.find((r) => r.id === selectedEventId);
      if (exact) return exact.id;
    }
    let bestId: string | null = null;
    let bestDiff = Infinity;
    for (const r of rows) {
      const diff = Math.abs(r.timestampMs - selectedTimeMs);
      if (diff < bestDiff) {
        bestDiff = diff;
        bestId = r.id;
      }
    }
    return bestId;
  }, [rows, selectedEventId, selectedTimeMs]);

  useEffect(() => {
    if (!focusedRowId || !listRef.current) return;
    const container = listRef.current;
    const targetEl = rowRefs.current.get(focusedRowId);
    if (!targetEl) return;

    const targetCenter =
      targetEl.offsetTop - container.clientHeight / 2 + targetEl.clientHeight / 2;
    container.scrollTo({
      top: Math.max(0, targetCenter),
      behavior: "smooth",
    });
  }, [focusedRowId]);

  return (
    <aside className="flex h-[430px] flex-col overflow-hidden rounded-2xl border border-zinc-800/90 bg-[#101316] lg:h-[452px]">
      <div
        ref={listRef}
        className="relative flex-1 divide-y divide-zinc-800/70 overflow-y-auto"
      >
        {rows.map((row) => {
          const isFocused = row.id === focusedRowId;
          if (row.kind === "minute") {
            return (
              <button
                key={row.id}
                ref={(el) => {
                  if (el) rowRefs.current.set(row.id, el);
                  else rowRefs.current.delete(row.id);
                }}
                type="button"
                onClick={() => onSelectTime(row.timestampMs, null)}
                className={`flex w-full items-center justify-between px-4 py-3 text-left font-mono text-xs transition ${
                  isFocused
                    ? "bg-[#1C2229] font-semibold text-[#E2C078]"
                    : "text-zinc-400 hover:bg-zinc-900/90 hover:text-zinc-200"
                }`}
              >
                <span>{row.label}</span>
              </button>
            );
          }

          const ev = row.event;
          const isFriendly = ev.killerTeamId === focusTeamId;

          const killerChamp =
            ev.killerChampionId !== null
              ? catalog?.champions[String(ev.killerChampionId)]
              : undefined;
          const victimChamp =
            ev.victimChampionId !== null
              ? catalog?.champions[String(ev.victimChampionId)]
              : undefined;

          return (
            <button
              key={row.id}
              ref={(el) => {
                if (el) rowRefs.current.set(row.id, el);
                else rowRefs.current.delete(row.id);
              }}
              type="button"
              onClick={() => onSelectTime(ev.timestampMs, ev.id)}
              className={`relative flex w-full items-center justify-between gap-2 px-4 py-2.5 pr-5 text-left transition ${
                isFocused
                  ? "bg-[#1C2229]"
                  : "hover:bg-zinc-900/80"
              }`}
            >
              <span
                className={`font-mono text-xs ${
                  isFocused ? "font-semibold text-[#E2C078]" : "text-zinc-300"
                }`}
              >
                {formatTimestampMs(ev.timestampMs)}
              </span>

              <div className="flex items-center gap-1.5">
                {/* Assist mini-icons */}
                {ev.assistChampionIds.length > 0 && (
                  <div className="flex items-center -space-x-1">
                    {ev.assistChampionIds.slice(0, 3).map((cid, idx) => {
                      const aChamp = catalog?.champions[String(cid)];
                      return (
                        <div
                          key={`${cid}-${idx}`}
                          title={aChamp?.name || `#${cid}`}
                          className="h-4 w-4 overflow-hidden rounded border border-zinc-700 bg-zinc-950"
                        >
                          {aChamp?.imageUrl ? (
                            <img
                              src={aChamp.imageUrl}
                              alt={aChamp.name}
                              width={16}
                              height={16}
                              className="h-full w-full object-cover"
                            />
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                )}

                {/* Killer portrait */}
                {killerChamp ? (
                  <img
                    src={killerChamp.imageUrl}
                    alt={killerChamp.name}
                    title={killerChamp.name}
                    width={28}
                    height={28}
                    className={`h-7 w-7 rounded border object-cover ${
                      isFriendly ? "border-sky-400/70" : "border-rose-400/70"
                    }`}
                  />
                ) : (
                  <span
                    className={`flex h-7 w-7 items-center justify-center rounded border text-[10px] font-bold ${
                      isFriendly
                        ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-300"
                        : "border-rose-500/50 bg-rose-500/15 text-rose-300"
                    }`}
                  >
                    {ev.killerTeamId === 100 ? "B" : "R"}
                  </span>
                )}

                {/* Event action icon */}
                <span className="text-zinc-400">
                  {ev.kind === "CHAMPION_KILL" ? (
                    <Swords className="h-3.5 w-3.5 text-amber-200/80" />
                  ) : ev.kind === "ELITE_MONSTER_KILL" ? (
                    <Diamond className="h-3.5 w-3.5 text-purple-300" />
                  ) : (
                    <Shield className="h-3.5 w-3.5 text-sky-300" />
                  )}
                </span>

                {/* Victim portrait or objective badge */}
                {victimChamp ? (
                  <img
                    src={victimChamp.imageUrl}
                    alt={victimChamp.name}
                    title={victimChamp.name}
                    width={28}
                    height={28}
                    className="h-7 w-7 rounded border border-zinc-700 object-cover"
                  />
                ) : (
                  <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] font-medium text-zinc-300">
                    {ev.kind === "ELITE_MONSTER_KILL" ? "Obj" : "Tower"}
                  </span>
                )}
              </div>

              {/* Team color accent strip on right edge */}
              <span
                className={`absolute top-1.5 right-0 bottom-1.5 w-1 rounded-l-full ${
                  isFriendly ? "bg-emerald-400" : "bg-rose-500"
                }`}
              />
            </button>
          );
        })}
      </div>
    </aside>
  );
}
