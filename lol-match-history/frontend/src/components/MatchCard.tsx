"use client";

import Link from "next/link";
import { Coins, Eye, Flame } from "lucide-react";

import {
  formatDuration,
  formatRelativeTime,
  formatRole,
  getQueueLabel,
} from "@/lib/lol-constants";
import type { MatchListItem, StaticCatalogResponse } from "@/types/api";

interface MatchCardProps {
  match: MatchListItem;
  region: string;
  catalog: StaticCatalogResponse | null;
  onSelectRiotId?: (riotId: string) => void;
}

export function MatchCard({
  match,
  region,
  catalog,
  onSelectRiotId,
}: MatchCardProps) {
  const { player } = match;
  const isWin = player.win;
  const champ = catalog?.champions[String(player.championId)];
  const keystone =
    player.keystoneId !== null ? catalog?.runes[String(player.keystoneId)] : undefined;

  const blueTeam = match.participants.filter((p) => p.teamId === 100);
  const redTeam = match.participants.filter((p) => p.teamId === 200);
  const itemSlots = Array.from({ length: 7 }, (_, i) => player.items[i] ?? 0);

  return (
    <article
      className={`relative overflow-hidden rounded-lg border bg-[#111519] transition ${
        isWin
          ? "border-[#232A31] hover:border-[#2EE5A5]/45"
          : "border-[#232A31] hover:border-[#F43F5E]/45"
      }`}
    >
      {/* Semantic win/loss state indicator */}
      <div
        className={`absolute inset-y-0 left-0 w-1 ${
          isWin ? "bg-[#2EE5A5]" : "bg-[#F43F5E]"
        }`}
      />

      <div className="grid grid-cols-1 gap-4 p-4 pl-5 lg:grid-cols-[150px_190px_1fr_250px_auto] lg:items-center">
        {/* Column 1: Queue & Result */}
        <div className="flex flex-row items-center justify-between gap-2 lg:flex-col lg:items-start">
          <div>
            <div className="text-xs font-semibold text-[#ECEFF4]">
              {getQueueLabel(match.queueId)}
            </div>
            <div className="mt-0.5 text-[11px] text-[#8A94A6]">
              {formatRelativeTime(match.gameCreation)}
            </div>
          </div>

          <div className="flex items-center gap-2 lg:mt-2 lg:flex-col lg:items-start lg:gap-1">
            <span
              className={`inline-flex items-center rounded px-2 py-0.5 text-xs font-semibold ${
                isWin
                  ? "bg-[#2EE5A5]/15 text-[#2EE5A5]"
                  : "bg-[#F43F5E]/15 text-[#F43F5E]"
              }`}
            >
              {isWin ? "Thắng" : "Thua"}
            </span>
            <span className="font-mono text-[11px] text-[#8A94A6]">
              {formatDuration(match.gameDuration)} • {match.patch}
            </span>
          </div>
        </div>

        {/* Column 2: Champion + Spells + Keystone */}
        <div className="flex items-center gap-3">
          <div className="h-14 w-14 shrink-0 overflow-hidden rounded-md border border-[#2D353F] bg-[#0B0E11]">
            {champ?.imageUrl ? (
              <img
                src={champ.imageUrl}
                alt={champ.name}
                width={56}
                height={56}
                className="h-14 w-14 object-cover"
              />
            ) : (
              <div className="flex h-full w-full items-center justify-center font-mono text-xs font-bold text-[#8A94A6]">
                #{player.championId}
              </div>
            )}
          </div>

          <div className="flex flex-col gap-1">
            <div className="flex items-center gap-1">
              {player.spells.slice(0, 2).map((spellId, idx) => {
                const spell = catalog?.spells[String(spellId)];
                return (
                  <div
                    key={`${spellId}-${idx}`}
                    title={spell?.name || `Spell #${spellId}`}
                    className="h-6 w-6 overflow-hidden rounded border border-[#2D353F] bg-[#0B0E11]"
                  >
                    {spell?.imageUrl ? (
                      <img
                        src={spell.imageUrl}
                        alt={spell.name}
                        width={24}
                        height={24}
                        className="h-6 w-6 object-cover"
                      />
                    ) : (
                      <span className="flex h-full w-full items-center justify-center font-mono text-[9px] text-[#687385]">
                        {spellId}
                      </span>
                    )}
                  </div>
                );
              })}

              {keystone && (
                <div
                  title={keystone.name}
                  className="h-6 w-6 overflow-hidden rounded-full border border-[#2D353F] bg-[#0B0E11] p-0.5"
                >
                  <img
                    src={keystone.imageUrl}
                    alt={keystone.name}
                    width={20}
                    height={20}
                    className="h-full w-full object-contain"
                  />
                </div>
              )}
            </div>

            <div className="text-sm font-semibold text-[#ECEFF4]">
              {champ?.name || `Tướng #${player.championId}`}
            </div>
            <div className="text-[11px] text-[#8A94A6]">
              {formatRole(player.teamPosition)}
            </div>
          </div>
        </div>

        {/* Column 3: KDA + CS + Items */}
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <div className="font-mono text-base font-bold text-[#ECEFF4]">
              {player.kills}
              <span className="mx-1 text-[#556070]">/</span>
              <span className="text-[#F43F5E]">{player.deaths}</span>
              <span className="mx-1 text-[#556070]">/</span>
              {player.assists}
            </div>
            <div className="font-mono text-xs font-semibold text-[#E2C078]">
              {player.kda.toFixed(2)} KDA
            </div>
            <div className="text-xs text-[#D8DEE9]">
              {player.csTotal} CS{" "}
              <span className="text-[#8A94A6]">({player.csPerMin.toFixed(1)}/m)</span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-[11px] text-[#8A94A6]">
            <span className="inline-flex items-center gap-1" title="Vàng kiếm được">
              <Coins className="h-3.5 w-3.5 text-[#687385]" />
              {(player.goldEarned / 1000).toFixed(1)}k
            </span>
            <span className="inline-flex items-center gap-1" title="Sát thương lên tướng">
              <Flame className="h-3.5 w-3.5 text-[#687385]" />
              {(player.damageToChamps / 1000).toFixed(1)}k dmg
            </span>
            <span className="inline-flex items-center gap-1" title="Điểm tầm nhìn">
              <Eye className="h-3.5 w-3.5 text-[#687385]" />
              {player.visionScore}
            </span>
          </div>

          {/* 7 item slots */}
          <div className="flex items-center gap-1">
            {itemSlots.map((itemId, slotIdx) => {
              const item = itemId > 0 ? catalog?.items[String(itemId)] : undefined;
              const isTrinket = slotIdx === 6;
              return (
                <div
                  key={slotIdx}
                  title={item?.name || (itemId > 0 ? `Item #${itemId}` : "")}
                  className={`h-7 w-7 overflow-hidden border bg-[#0B0E11] ${
                    isTrinket
                      ? "ml-1 rounded-full border-[#E2C078]/35"
                      : "rounded border-[#262D35]"
                  }`}
                >
                  {item?.imageUrl ? (
                    <img
                      src={item.imageUrl}
                      alt={item.name || `Item #${itemId}`}
                      width={28}
                      height={28}
                      className="h-7 w-7 object-cover"
                    />
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>

        {/* Column 4: 10-player Blue vs Red Roster */}
        <div className="hidden grid-cols-2 gap-x-3 gap-y-1 text-[11px] sm:grid">
          {[blueTeam, redTeam].map((team, tIdx) => (
            <div key={tIdx} className="space-y-1">
              {team.slice(0, 5).map((p) => {
                const pChamp = catalog?.champions[String(p.championId)];
                const isSelf = p.puuid === player.puuid;
                const displayName = p.riotId || pChamp?.name || "Người chơi";
                return (
                  <div
                    key={p.puuid}
                    className={`flex items-center gap-1.5 truncate ${
                      isSelf ? "font-semibold text-[#E2C078]" : "text-[#8A94A6]"
                    }`}
                  >
                    <div className="h-4 w-4 shrink-0 overflow-hidden rounded border border-[#262D35] bg-[#0B0E11]">
                      {pChamp?.imageUrl ? (
                        <img
                          src={pChamp.imageUrl}
                          alt={pChamp.name}
                          width={16}
                          height={16}
                          className="h-4 w-4 object-cover"
                        />
                      ) : null}
                    </div>
                    {p.riotId && !isSelf && onSelectRiotId ? (
                      <button
                        type="button"
                        onClick={() => onSelectRiotId(p.riotId!)}
                        className="truncate text-left transition hover:text-[#ECEFF4]"
                        title={`Tra cứu ${p.riotId}`}
                      >
                        {displayName}
                      </button>
                    ) : (
                      <span className="truncate">{displayName}</span>
                    )}
                  </div>
                );
              })}
            </div>
          ))}
        </div>

        {/* Column 5: Review Link */}
        <div className="flex justify-end lg:justify-center">
          <Link
            href={`/matches/${encodeURIComponent(match.matchId)}?focusPuuid=${encodeURIComponent(player.puuid)}&region=${encodeURIComponent(region)}`}
            className="inline-flex h-9 items-center rounded-md border border-[#2D353F] bg-[#171C21] px-3.5 text-xs font-semibold text-[#ECEFF4] transition hover:border-[#E2C078]/70 hover:text-[#E2C078]"
          >
            Phân tích
          </Link>
        </div>
      </div>
    </article>
  );
}
