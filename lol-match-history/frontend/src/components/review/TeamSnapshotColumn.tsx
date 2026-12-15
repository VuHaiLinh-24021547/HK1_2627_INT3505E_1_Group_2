"use client";

import { Coins, Crown, Flame, Shield, Skull, Swords } from "lucide-react";

import { formatRole } from "@/lib/lol-constants";
import type {
  PlayerSnapshot,
  TeamObjectivesSnapshot,
} from "@/lib/review-snapshot";
import type {
  AnalyticsPlayerContribution,
  StaticCatalogResponse,
} from "@/types/api";

interface TeamSnapshotColumnProps {
  title: string;
  side: "friendly" | "enemy";
  stats: TeamObjectivesSnapshot;
  players: PlayerSnapshot[];
  catalog: StaticCatalogResponse | null;
  contributionsByPuuid?: Record<string, AnalyticsPlayerContribution>;
  mvpPuuid?: string | null;
}

export function TeamSnapshotColumn({
  title,
  side,
  stats,
  players,
  catalog,
  contributionsByPuuid,
  mvpPuuid,
}: TeamSnapshotColumnProps) {
  const isFriendly = side === "friendly";

  return (
    <div className="flex flex-col gap-2.5">
      {/* Team Summary Header */}
      <div className="rounded-xl border border-zinc-800/90 bg-[#101316] px-4 py-3">
        <div
          className={`flex items-center justify-between ${
            isFriendly ? "flex-row" : "flex-row-reverse"
          }`}
        >
          <span className="text-sm font-semibold text-zinc-100">{title}</span>
          <span
            className={`inline-flex items-center gap-1.5 font-mono text-lg font-bold ${
              isFriendly ? "text-emerald-400" : "text-rose-400"
            }`}
          >
            <Swords className="h-4 w-4" />
            {stats.kills}
          </span>
        </div>

        <div
          className={`mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-400 ${
            isFriendly ? "flex-row" : "flex-row-reverse"
          }`}
        >
          <div className="flex items-center gap-3">
            <span className="inline-flex items-center gap-1" title="Trụ">
              <Shield className="h-3 w-3 text-zinc-500" />
              {stats.towers}
            </span>
            <span className="inline-flex items-center gap-1" title="Rồng">
              <Flame className="h-3 w-3 text-zinc-500" />
              {stats.dragons}
            </span>
            <span className="inline-flex items-center gap-1" title="Baron">
              <Crown className="h-3 w-3 text-zinc-500" />
              {stats.barons}
            </span>
            <span className="inline-flex items-center gap-1" title="Sứ giả / Sâu hư không">
              <Skull className="h-3 w-3 text-zinc-500" />
              {stats.heralds}
            </span>
          </div>

          <span className="inline-flex items-center gap-1 font-mono font-medium text-zinc-300">
            <Coins className="h-3 w-3 text-zinc-500" />
            {(stats.gold / 1000).toFixed(1)}K
          </span>
        </div>
      </div>

      {/* 5 Player Snapshot Cards */}
      <div className="flex flex-col gap-2">
        {players.map((snap) => {
          const p = snap.participant;
          const champ = catalog?.champions[String(p.championId)];
          const keystone =
            p.keystoneId !== null ? catalog?.runes[String(p.keystoneId)] : undefined;
          const contrib = contributionsByPuuid?.[p.puuid];
          const totalWpa = contrib?.totalImpact ?? null;
          const isMvp = Boolean(mvpPuuid && p.puuid === mvpPuuid && totalWpa !== null && totalWpa > 0);

          return (
            <div
              key={p.puuid}
              className={`flex items-center justify-between gap-2 rounded-xl border px-3 py-2.5 transition ${
                p.isFocus
                  ? "border-emerald-400/70 bg-emerald-500/[0.06]"
                  : "border-zinc-800/80 bg-[#101316] hover:border-zinc-700"
              }`}
            >
              {/* Champion + Level + Keystone + Spells */}
              <div className="flex items-center gap-2">
                <div className="relative h-11 w-11 shrink-0">
                  <div
                    className={`h-11 w-11 overflow-hidden rounded-full border border-zinc-700 bg-zinc-950 ${
                      snap.isDead ? "opacity-55 grayscale" : ""
                    }`}
                  >
                    {champ?.imageUrl ? (
                      <img
                        src={champ.imageUrl}
                        alt={champ.name}
                        title={`${champ.name}${p.riotId ? ` — ${p.riotId}` : ""}`}
                        width={44}
                        height={44}
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <span className="flex h-full w-full items-center justify-center text-[10px] font-bold text-zinc-400">
                        #{p.championId}
                      </span>
                    )}
                  </div>

                  {/* Level pill */}
                  <span className="absolute -bottom-1 -left-1 flex h-5 min-w-5 items-center justify-center rounded-full border border-zinc-700 bg-zinc-950 px-1 font-mono text-[10px] font-bold text-zinc-100">
                    {snap.level}
                  </span>

                  {/* Death timer badge */}
                  {snap.isDead && (
                    <span className="absolute -top-1 -left-1 flex h-5 min-w-5 items-center justify-center rounded-full border border-rose-500/70 bg-zinc-950 px-1 font-mono text-[10px] font-bold text-rose-400">
                      {snap.deathTimerSec}
                    </span>
                  )}

                  {/* Keystone badge */}
                  {keystone && (
                    <span
                      title={keystone.name}
                      className="absolute -top-1 -right-1 h-5 w-5 overflow-hidden rounded-full border border-zinc-700 bg-zinc-950 p-0.5"
                    >
                      <img
                        src={keystone.imageUrl}
                        alt={keystone.name}
                        width={16}
                        height={16}
                        className="h-full w-full object-contain"
                      />
                    </span>
                  )}
                </div>

                {/* 2 Summoner Spells */}
                <div className="flex flex-col gap-1">
                  {p.spells.slice(0, 2).map((spellId, idx) => {
                    const spell = catalog?.spells[String(spellId)];
                    return (
                      <div
                        key={`${spellId}-${idx}`}
                        title={spell?.name || `Spell #${spellId}`}
                        className="h-5 w-5 overflow-hidden rounded border border-zinc-700/90 bg-zinc-950"
                      >
                        {spell?.imageUrl ? (
                          <img
                            src={spell.imageUrl}
                            alt={spell.name}
                            width={20}
                            height={20}
                            className="h-full w-full object-cover"
                          />
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* KDA, CS & WPA% */}
              <div className="min-w-0 flex-1 px-1">
                <div className="flex flex-wrap items-center gap-1.5 text-xs font-bold text-zinc-100">
                  <span className="font-mono">
                    {snap.kills} / {snap.deaths} / {snap.assists}
                  </span>
                  {totalWpa !== null && (
                    <span
                      title={`Đóng góp WPA% — Giao tranh: ${contrib!.combatImpact >= 0 ? "+" : ""}${contrib!.combatImpact.toFixed(1)}% | Mục tiêu: ${contrib!.objectiveImpact >= 0 ? "+" : ""}${contrib!.objectiveImpact.toFixed(1)}% | Đi đường: ${contrib!.laningImpact >= 0 ? "+" : ""}${contrib!.laningImpact.toFixed(1)}%`}
                      className={`inline-flex items-center rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                        totalWpa >= 0
                          ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30"
                          : "bg-rose-500/15 text-rose-300 border border-rose-500/30"
                      }`}
                    >
                      {totalWpa >= 0 ? "+" : ""}
                      {totalWpa.toFixed(1)}% WPA
                    </span>
                  )}
                  {isMvp && (
                    <span
                      title="Người chơi đóng góp WPA% cao nhất trận"
                      className="inline-flex items-center rounded border border-amber-400/50 bg-amber-500/20 px-1 py-0.5 font-mono text-[9px] font-bold text-amber-300"
                    >
                      MVP
                    </span>
                  )}
                </div>
                <div className="mt-0.5 text-[11px] text-zinc-400">
                  {snap.kda.toFixed(2)} KDA
                </div>
                <div className="truncate text-[11px] text-zinc-400">
                  {snap.cs} CS ({snap.csPerMin.toFixed(2)})
                </div>
                <div className="mt-0.5 truncate text-[10px] text-zinc-500">
                  {p.riotId || formatRole(p.teamPosition)}
                </div>
              </div>

              {/* 2x4 Item Grid (6 items + trinket) */}
              <div className="grid shrink-0 grid-cols-4 gap-1">
                {[0, 1, 2, 6, 3, 4, 5].map((slotIdx) => {
                  const itemId = snap.items[slotIdx] ?? 0;
                  const item = itemId > 0 ? catalog?.items[String(itemId)] : undefined;
                  const isTrinket = slotIdx === 6;
                  return (
                    <div
                      key={slotIdx}
                      title={item?.name || (itemId > 0 ? `Item #${itemId}` : "")}
                      className={`h-6 w-6 overflow-hidden rounded border bg-zinc-950/90 ${
                        isTrinket
                          ? "border-amber-500/40"
                          : "border-zinc-800"
                      }`}
                    >
                      {item?.imageUrl ? (
                        <img
                          src={item.imageUrl}
                          alt={item.name || `Item #${itemId}`}
                          width={24}
                          height={24}
                          className="h-full w-full object-cover"
                        />
                      ) : null}
                    </div>
                  );
                })}
                {/* 8th slot placeholder to balance 2x4 grid */}
                <div className="h-6 w-6 rounded border border-zinc-800/40 bg-zinc-950/40" />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
