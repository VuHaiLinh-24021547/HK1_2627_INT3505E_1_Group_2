"use client";

import { useMemo, useState } from "react";
import { Diamond, Shield, Swords } from "lucide-react";

import {
  formatTimestampMs,
  type PlayerSnapshot,
} from "@/lib/review-snapshot";
import type {
  AnalyticsEventPoint,
  StaticCatalogResponse,
  TimelineKeyEvent,
} from "@/types/api";

interface SummonersRiftMinimapProps {
  focusWinProb: number;
  enemyWinProb: number;
  focusTeamId: number;
  yourTeamPlayers: PlayerSnapshot[];
  enemyTeamPlayers: PlayerSnapshot[];
  selectedTimeMs: number;
  nearestEvent: AnalyticsEventPoint | null;
  keyEvents: TimelineKeyEvent[];
  catalog: StaticCatalogResponse | null;
}

// Official Riot Match-V5 coordinate domain for Summoner's Rift (map11.png)
const MAP_MIN = -120;
const MAP_MAX = 14870;
const MAP_SPAN = MAP_MAX - MAP_MIN;
const INHIBITOR_RESPAWN_MS = 300_000;

interface MapStructure {
  id: string;
  teamId: 100 | 200;
  kind: "TOWER_BUILDING" | "INHIBITOR_BUILDING";
  laneType: "TOP_LANE" | "MID_LANE" | "BOT_LANE";
  towerType?: "OUTER_TURRET" | "INNER_TURRET" | "BASE_TURRET" | "NEXUS_TURRET";
  x: number;
  y: number;
}

const SUMMONERS_RIFT_STRUCTURES: MapStructure[] = [
  // Blue Team (100) Towers
  { id: "b-top-1", teamId: 100, kind: "TOWER_BUILDING", laneType: "TOP_LANE", towerType: "OUTER_TURRET", x: 981, y: 10441 },
  { id: "b-top-2", teamId: 100, kind: "TOWER_BUILDING", laneType: "TOP_LANE", towerType: "INNER_TURRET", x: 1512, y: 6699 },
  { id: "b-top-3", teamId: 100, kind: "TOWER_BUILDING", laneType: "TOP_LANE", towerType: "BASE_TURRET", x: 1169, y: 4287 },
  { id: "b-mid-1", teamId: 100, kind: "TOWER_BUILDING", laneType: "MID_LANE", towerType: "OUTER_TURRET", x: 5846, y: 6396 },
  { id: "b-mid-2", teamId: 100, kind: "TOWER_BUILDING", laneType: "MID_LANE", towerType: "INNER_TURRET", x: 5048, y: 4812 },
  { id: "b-mid-3", teamId: 100, kind: "TOWER_BUILDING", laneType: "MID_LANE", towerType: "BASE_TURRET", x: 3651, y: 3696 },
  { id: "b-bot-1", teamId: 100, kind: "TOWER_BUILDING", laneType: "BOT_LANE", towerType: "OUTER_TURRET", x: 10504, y: 1029 },
  { id: "b-bot-2", teamId: 100, kind: "TOWER_BUILDING", laneType: "BOT_LANE", towerType: "INNER_TURRET", x: 6919, y: 1483 },
  { id: "b-bot-3", teamId: 100, kind: "TOWER_BUILDING", laneType: "BOT_LANE", towerType: "BASE_TURRET", x: 4281, y: 1253 },
  { id: "b-nex-1", teamId: 100, kind: "TOWER_BUILDING", laneType: "MID_LANE", towerType: "NEXUS_TURRET", x: 1748, y: 2270 },
  { id: "b-nex-2", teamId: 100, kind: "TOWER_BUILDING", laneType: "MID_LANE", towerType: "NEXUS_TURRET", x: 2177, y: 1807 },

  // Blue Team (100) Inhibitors
  { id: "b-inh-top", teamId: 100, kind: "INHIBITOR_BUILDING", laneType: "TOP_LANE", x: 1171, y: 3571 },
  { id: "b-inh-mid", teamId: 100, kind: "INHIBITOR_BUILDING", laneType: "MID_LANE", x: 3203, y: 3208 },
  { id: "b-inh-bot", teamId: 100, kind: "INHIBITOR_BUILDING", laneType: "BOT_LANE", x: 3452, y: 1236 },

  // Red Team (200) Towers
  { id: "r-top-1", teamId: 200, kind: "TOWER_BUILDING", laneType: "TOP_LANE", towerType: "OUTER_TURRET", x: 4318, y: 13875 },
  { id: "r-top-2", teamId: 200, kind: "TOWER_BUILDING", laneType: "TOP_LANE", towerType: "INNER_TURRET", x: 7943, y: 13411 },
  { id: "r-top-3", teamId: 200, kind: "TOWER_BUILDING", laneType: "TOP_LANE", towerType: "BASE_TURRET", x: 10481, y: 13650 },
  { id: "r-mid-1", teamId: 200, kind: "TOWER_BUILDING", laneType: "MID_LANE", towerType: "OUTER_TURRET", x: 8955, y: 8510 },
  { id: "r-mid-2", teamId: 200, kind: "TOWER_BUILDING", laneType: "MID_LANE", towerType: "INNER_TURRET", x: 9767, y: 10113 },
  { id: "r-mid-3", teamId: 200, kind: "TOWER_BUILDING", laneType: "MID_LANE", towerType: "BASE_TURRET", x: 11134, y: 11207 },
  { id: "r-bot-1", teamId: 200, kind: "TOWER_BUILDING", laneType: "BOT_LANE", towerType: "OUTER_TURRET", x: 13866, y: 4505 },
  { id: "r-bot-2", teamId: 200, kind: "TOWER_BUILDING", laneType: "BOT_LANE", towerType: "INNER_TURRET", x: 13327, y: 8226 },
  { id: "r-bot-3", teamId: 200, kind: "TOWER_BUILDING", laneType: "BOT_LANE", towerType: "BASE_TURRET", x: 13624, y: 10572 },
  { id: "r-nex-1", teamId: 200, kind: "TOWER_BUILDING", laneType: "MID_LANE", towerType: "NEXUS_TURRET", x: 12611, y: 13084 },
  { id: "r-nex-2", teamId: 200, kind: "TOWER_BUILDING", laneType: "MID_LANE", towerType: "NEXUS_TURRET", x: 13052, y: 12612 },

  // Red Team (200) Inhibitors
  { id: "r-inh-top", teamId: 200, kind: "INHIBITOR_BUILDING", laneType: "TOP_LANE", x: 11261, y: 13676 },
  { id: "r-inh-mid", teamId: 200, kind: "INHIBITOR_BUILDING", laneType: "MID_LANE", x: 11598, y: 11667 },
  { id: "r-inh-bot", teamId: 200, kind: "INHIBITOR_BUILDING", laneType: "BOT_LANE", x: 13604, y: 11316 },
];

function toMapPercent(x: number, y: number): { left: number; top: number } {
  const clampedX = Math.max(MAP_MIN, Math.min(MAP_MAX, x));
  const clampedY = Math.max(MAP_MIN, Math.min(MAP_MAX, y));
  return {
    left: ((clampedX - MAP_MIN) / MAP_SPAN) * 100,
    top: (1 - (clampedY - MAP_MIN) / MAP_SPAN) * 100,
  };
}

function TowerGlyph({ color }: { color: string }) {
  return (
    <svg viewBox="0 0 16 20" className="h-3.5 w-3 drop-shadow-[0_1px_2px_rgba(0,0,0,0.9)]">
      <path
        d="M3 2 L6 4.5 L8 1.5 L10 4.5 L13 2 L12.5 8 L10.5 9.5 L11.5 18 L4.5 18 L5.5 9.5 L3.5 8 Z"
        fill={color}
        stroke="#090D10"
        strokeWidth="1.2"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function SummonersRiftMinimap({
  focusWinProb,
  enemyWinProb,
  focusTeamId,
  yourTeamPlayers,
  enemyTeamPlayers,
  selectedTimeMs,
  nearestEvent,
  keyEvents,
  catalog,
}: SummonersRiftMinimapProps) {
  const resolvedPatch =
    catalog?.patch && /^\d+\.\d+\.\d+$/.test(catalog.patch)
      ? catalog.patch
      : "15.10.1";
  const ddragonMapUrl = `https://ddragon.leagueoflegends.com/cdn/${resolvedPatch}/img/map/map11.png`;
  const [mapSrc, setMapSrc] = useState<string>(ddragonMapUrl);

  const destroyedStructureIds = useMemo(() => {
    const destroyedTowers = new Set<string>();
    const lastInhibDestroyMs = new Map<string, number>();

    for (const ev of keyEvents) {
      if (ev.type !== "BUILDING_KILL" || ev.timestampMs > selectedTimeMs) continue;

      const ownerTeam: 100 | 200 | null =
        ev.teamId === 100 || ev.teamId === 200
          ? ev.teamId
          : ev.killerTeamId === 100
            ? 200
            : ev.killerTeamId === 200
              ? 100
              : null;
      if (!ownerTeam) continue;

      const bType = ev.buildingType;
      const candidates = SUMMONERS_RIFT_STRUCTURES.filter(
        (s) => s.teamId === ownerTeam && (!bType || s.kind === bType),
      );
      if (candidates.length === 0) continue;

      let matched: MapStructure | undefined;
      if (ev.position && typeof ev.position.x === "number" && typeof ev.position.y === "number") {
        const px = ev.position.x;
        const py = ev.position.y;
        let bestDist = Infinity;
        for (const c of candidates) {
          const dist = (c.x - px) ** 2 + (c.y - py) ** 2;
          if (dist < bestDist) {
            bestDist = dist;
            matched = c;
          }
        }
      } else {
        matched = candidates.find(
          (c) =>
            (!ev.laneType || c.laneType === ev.laneType) &&
            (!ev.towerType || c.towerType === ev.towerType) &&
            !destroyedTowers.has(c.id),
        );
      }

      if (!matched) continue;
      if (matched.kind === "INHIBITOR_BUILDING") {
        lastInhibDestroyMs.set(matched.id, ev.timestampMs);
      } else {
        destroyedTowers.add(matched.id);
      }
    }

    for (const [id, ts] of lastInhibDestroyMs.entries()) {
      if (selectedTimeMs - ts < INHIBITOR_RESPAWN_MS) {
        destroyedTowers.add(id);
      }
    }
    return destroyedTowers;
  }, [keyEvents, selectedTimeMs]);

  const allPlayers = [
    ...yourTeamPlayers.map((p) => ({ ...p, isFriendly: true })),
    ...enemyTeamPlayers.map((p) => ({ ...p, isFriendly: false })),
  ];

  const eventKillerChamp =
    nearestEvent?.killerChampionId !== null && nearestEvent?.killerChampionId !== undefined
      ? catalog?.champions[String(nearestEvent.killerChampionId)]
      : undefined;
  const eventVictimChamp =
    nearestEvent?.victimChampionId !== null && nearestEvent?.victimChampionId !== undefined
      ? catalog?.champions[String(nearestEvent.victimChampionId)]
      : undefined;
  const eventIsFriendly = nearestEvent?.killerTeamId === focusTeamId;

  const eventPos =
    nearestEvent?.position &&
    typeof nearestEvent.position.x === "number" &&
    typeof nearestEvent.position.y === "number"
      ? toMapPercent(nearestEvent.position.x, nearestEvent.position.y)
      : null;

  return (
    <div className="flex flex-col gap-3">
      {/* Win Probability Progress Bar Card */}
      <div className="rounded-xl border border-zinc-800/90 bg-[#101316] px-4 py-3">
        <div className="mb-2 text-xs font-medium text-zinc-400">
          Win probability
        </div>
        <div className="flex items-center gap-3">
          <span className="w-12 shrink-0 font-mono text-sm font-bold text-emerald-400">
            {focusWinProb.toFixed(1)}%
          </span>

          <div className="relative flex h-2.5 flex-1 overflow-hidden rounded-full bg-zinc-800">
            <div
              className="h-full bg-emerald-400 transition-all duration-200"
              style={{ width: `${Math.max(0, Math.min(100, focusWinProb))}%` }}
            />
            <div
              className="h-full bg-rose-500 transition-all duration-200"
              style={{ width: `${Math.max(0, Math.min(100, enemyWinProb))}%` }}
            />
            <span className="pointer-events-none absolute top-0 bottom-0 left-1/2 w-0.5 -translate-x-1/2 bg-zinc-950/90" />
          </div>

          <span className="w-12 shrink-0 text-right font-mono text-sm font-bold text-rose-400">
            {enemyWinProb.toFixed(1)}%
          </span>
        </div>
      </div>

      {/* Official Summoner's Rift Minimap (Data Dragon map11.png + local fallback) */}
      <div className="relative aspect-square w-full overflow-hidden rounded-xl border border-[#232A31] bg-[#0B0E11]">
        <img
          src={mapSrc}
          alt="Summoner's Rift Minimap"
          width={512}
          height={512}
          onError={() => {
            if (mapSrc !== "/images/map11.png") {
              setMapSrc("/images/map11.png");
            }
          }}
          className="h-full w-full object-cover brightness-90 contrast-105 select-none"
        />

        {/* Towers & Inhibitors */}
        {SUMMONERS_RIFT_STRUCTURES.map((s) => {
          const pos = toMapPercent(s.x, s.y);
          const isDestroyed = destroyedStructureIds.has(s.id);
          const aliveColor = s.teamId === 100 ? "#3B82F6" : "#EF4444";
          const deadColor = "#52525B";

          return (
            <div
              key={s.id}
              title={`${s.teamId === 100 ? "Blue" : "Red"} ${s.kind === "INHIBITOR_BUILDING" ? "Inhibitor" : s.towerType || "Turret"}${isDestroyed ? " (Destroyed)" : ""}`}
              className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-1/2"
              style={{ left: `${pos.left}%`, top: `${pos.top}%` }}
            >
              {s.kind === "INHIBITOR_BUILDING" ? (
                <span
                  className="block h-2.5 w-2.5 rounded-full border border-[#090D10] shadow-sm"
                  style={{
                    backgroundColor: isDestroyed ? "#3F3F46" : aliveColor,
                    opacity: isDestroyed ? 0.75 : 0.95,
                  }}
                />
              ) : (
                <span style={{ opacity: isDestroyed ? 0.7 : 0.95 }}>
                  <TowerGlyph color={isDestroyed ? deadColor : aliveColor} />
                </span>
              )}
            </div>
          );
        })}

        {/* Active Event Location Marker (static ring, no endless pulse per R-19) */}
        {eventPos && (
          <div
            className="pointer-events-none absolute z-20 -translate-x-1/2 -translate-y-1/2"
            style={{ left: `${eventPos.left}%`, top: `${eventPos.top}%` }}
          >
            <span
              className={`block h-8 w-8 rounded-full border-2 ${
                eventIsFriendly
                  ? "border-[#2EE5A5] bg-[#2EE5A5]/20"
                  : "border-[#F43F5E] bg-[#F43F5E]/20"
              }`}
            />
          </div>
        )}

        {/* 10 Champion Position Pins (with slight radial spread when overlapping at an event) */}
        {(() => {
          const positioned = allPlayers
            .filter((pl) => pl.x !== null && pl.y !== null)
            .map((pl) => ({ pl, pos: toMapPercent(pl.x!, pl.y!) }));

          // Group pins within 2% distance so killer, victim, and assisters around an event stay visible
          const visited = new Set<number>();
          const displayCoords = positioned.map(({ pos }) => ({ ...pos }));
          for (let i = 0; i < positioned.length; i++) {
            if (visited.has(i)) continue;
            const cluster = [i];
            visited.add(i);
            for (let j = i + 1; j < positioned.length; j++) {
              if (visited.has(j)) continue;
              const dx = positioned[j]!.pos.left - positioned[i]!.pos.left;
              const dy = positioned[j]!.pos.top - positioned[i]!.pos.top;
              if (Math.hypot(dx, dy) < 2.2) {
                cluster.push(j);
                visited.add(j);
              }
            }
            if (cluster.length > 1) {
              const cx = cluster.reduce((sum, idx) => sum + positioned[idx]!.pos.left, 0) / cluster.length;
              const cy = cluster.reduce((sum, idx) => sum + positioned[idx]!.pos.top, 0) / cluster.length;
              const radius = cluster.length === 2 ? 2.4 : 3.2;
              cluster.forEach((idx, k) => {
                const angle = (2 * Math.PI * k) / cluster.length - Math.PI / 4;
                displayCoords[idx] = {
                  left: Math.max(3, Math.min(97, cx + Math.cos(angle) * radius)),
                  top: Math.max(3, Math.min(97, cy + Math.sin(angle) * radius)),
                };
              });
            }
          }

          return positioned.map(({ pl }, idx) => {
            const pos = displayCoords[idx]!;
            const champ = catalog?.champions[String(pl.participant.championId)];
            return (
              <div
                key={pl.participant.puuid}
                title={`${champ?.name || `#${pl.participant.championId}`} (${pl.participant.riotId || ""})`}
                className={`absolute -translate-x-1/2 -translate-y-1/2 transition-all duration-200 ${
                  pl.participant.isFocus ? "z-30" : pl.isFriendly ? "z-25" : "z-20"
                }`}
                style={{ left: `${pos.left}%`, top: `${pos.top}%` }}
              >
                <div
                  className={`h-7 w-7 overflow-hidden rounded-full border-2 bg-zinc-950 shadow-md ${
                    pl.participant.isFocus
                      ? "border-[#E2C078] ring-2 ring-[#E2C078]/50"
                      : pl.isFriendly
                        ? "border-[#2EE5A5]"
                        : "border-[#F43F5E]"
                  } ${pl.isDead ? "opacity-45 grayscale" : ""}`}
                >
                  {champ?.imageUrl ? (
                    <img
                      src={champ.imageUrl}
                      alt={champ.name}
                      width={28}
                      height={28}
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <span className="flex h-full w-full items-center justify-center text-[9px] font-bold text-zinc-300">
                      {pl.participant.championId}
                    </span>
                  )}
                </div>
              </div>
            );
          });
        })()}
      </div>

      {/* Selected Event Strip Below Minimap */}
      <div className="relative flex items-center justify-between overflow-hidden rounded-xl border border-zinc-800/90 bg-[#101316] px-4 py-3 pr-5">
        <div className="flex items-center gap-3">
          <span className="font-mono text-xs text-zinc-400">
            {formatTimestampMs(nearestEvent?.timestampMs ?? selectedTimeMs)}
          </span>

          {nearestEvent ? (
            <div className="flex items-center gap-2">
              {eventKillerChamp && (
                <img
                  src={eventKillerChamp.imageUrl}
                  alt={eventKillerChamp.name}
                  width={28}
                  height={28}
                  className="h-7 w-7 rounded border border-zinc-700 object-cover"
                />
              )}
              {nearestEvent.kind === "CHAMPION_KILL" ? (
                <Swords className="h-3.5 w-3.5 text-amber-200/80" />
              ) : nearestEvent.kind === "ELITE_MONSTER_KILL" ? (
                <Diamond className="h-3.5 w-3.5 text-purple-300" />
              ) : (
                <Shield className="h-3.5 w-3.5 text-sky-300" />
              )}
              {eventVictimChamp ? (
                <img
                  src={eventVictimChamp.imageUrl}
                  alt={eventVictimChamp.name}
                  width={28}
                  height={28}
                  className="h-7 w-7 rounded border border-zinc-700 object-cover"
                />
              ) : (
                <span className="text-xs font-medium text-zinc-300">
                  {nearestEvent.kind === "ELITE_MONSTER_KILL" ? "Objective" : "Structure"}
                </span>
              )}
            </div>
          ) : (
            <span className="text-xs text-zinc-500">Không có sự kiện nổi bật</span>
          )}
        </div>

        {nearestEvent && (
          <span
            className={`font-mono text-xs font-semibold ${
              nearestEvent.probDelta >= 0 ? "text-emerald-400" : "text-rose-400"
            }`}
          >
            {nearestEvent.probDelta >= 0 ? "+" : ""}
            {nearestEvent.probDelta.toFixed(1)}%
          </span>
        )}

        <span
          className={`absolute top-2 right-0 bottom-2 w-1 rounded-l-full ${
            eventIsFriendly ? "bg-emerald-400" : "bg-rose-500"
          }`}
        />
      </div>
    </div>
  );
}
