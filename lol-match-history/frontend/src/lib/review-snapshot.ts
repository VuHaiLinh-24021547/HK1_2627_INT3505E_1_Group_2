import type {
  AnalyticsEventPoint,
  MatchReviewResponse,
  ReviewParticipant,
} from "@/types/api";

export interface ChartPoint {
  id: string;
  timestampMs: number;
  focusWinProb: number;
  focusImpactCumulative: number;
  probDelta: number;
  event?: AnalyticsEventPoint;
}

export interface PlayerSnapshot {
  participant: ReviewParticipant;
  level: number;
  gold: number;
  cs: number;
  csPerMin: number;
  kills: number;
  deaths: number;
  assists: number;
  kda: number;
  items: number[];
  x: number | null;
  y: number | null;
  isDead: boolean;
  deathTimerSec: number;
}

export interface TeamObjectivesSnapshot {
  kills: number;
  gold: number;
  towers: number;
  dragons: number;
  barons: number;
  heralds: number;
}

export interface MatchSnapshotAtTime {
  timestampMs: number;
  focusTeamId: number;
  focusWinProb: number;
  enemyWinProb: number;
  focusImpactCumulative: number;
  yourTeamPlayers: PlayerSnapshot[];
  enemyTeamPlayers: PlayerSnapshot[];
  yourTeamStats: TeamObjectivesSnapshot;
  enemyTeamStats: TeamObjectivesSnapshot;
  nearestEvent: AnalyticsEventPoint | null;
}

const TRINKET_IDS = new Set([3340, 3363, 3364, 3330, 2052]);

export function formatTimestampMs(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return `${mins.toString().padStart(2, "0")}:${secs.toString().padStart(2, "0")}`;
}

export function buildChartSeries(review: MatchReviewResponse): ChartPoint[] {
  const analytics = review.analytics;
  if (!analytics) return [];

  const points: ChartPoint[] = [];

  for (const frame of analytics.winProbabilityFrames) {
    points.push({
      id: `min-${frame.minute}`,
      timestampMs: frame.minute * 60_000,
      focusWinProb: frame.focusWinProb,
      focusImpactCumulative: frame.focusImpactCumulative,
      probDelta: frame.focusImpactDelta,
    });
  }

  for (const ev of analytics.eventTimeline) {
    points.push({
      id: ev.id,
      timestampMs: ev.timestampMs,
      focusWinProb: ev.focusWinProb,
      focusImpactCumulative: ev.focusImpactCumulative,
      probDelta: ev.probDelta,
      event: ev,
    });
  }

  points.sort((a, b) => a.timestampMs - b.timestampMs);

  // Deduplicate identical timestamps, preferring event points over minute markers
  const deduped: ChartPoint[] = [];
  for (const pt of points) {
    const prev = deduped[deduped.length - 1];
    if (prev && prev.timestampMs === pt.timestampMs) {
      if (pt.event && !prev.event) {
        deduped[deduped.length - 1] = pt;
      }
    } else {
      deduped.push(pt);
    }
  }

  return deduped;
}

export function resolveFocusTeamId(review: MatchReviewResponse): number {
  const focusPlayer = review.participants.find((p) => p.isFocus);
  return focusPlayer?.teamId ?? 100;
}

function reconstructItemsAtTime(
  participant: ReviewParticipant,
  review: MatchReviewResponse,
  timestampMs: number,
  isNearEnd: boolean,
): number[] {
  const allEvents = review.timeline?.itemEvents;
  const pid = participant.participantId;
  if (isNearEnd || !allEvents || allEvents.length === 0 || pid === null) {
    return Array.from({ length: 7 }, (_, i) => participant.items[i] ?? 0);
  }

  const bag: number[] = [];
  let trinket = 0;

  for (const ev of allEvents) {
    if (ev.timestampMs > timestampMs) break;
    if (ev.participantId !== pid) continue;

    if (ev.type === "ITEM_PURCHASED" && ev.itemId) {
      if (TRINKET_IDS.has(ev.itemId)) {
        trinket = ev.itemId;
      } else if (bag.length < 6) {
        bag.push(ev.itemId);
      } else {
        bag[5] = ev.itemId;
      }
    } else if (
      (ev.type === "ITEM_SOLD" || ev.type === "ITEM_DESTROYED") &&
      ev.itemId
    ) {
      if (ev.itemId === trinket) {
        trinket = 0;
      } else {
        const idx = bag.lastIndexOf(ev.itemId);
        if (idx !== -1) bag.splice(idx, 1);
      }
    } else if (ev.type === "ITEM_UNDO") {
      if (ev.beforeId && ev.beforeId > 0) {
        if (ev.beforeId === trinket) {
          trinket = 0;
        } else {
          const idx = bag.lastIndexOf(ev.beforeId);
          if (idx !== -1) bag.splice(idx, 1);
        }
      }
      if (ev.afterId && ev.afterId > 0) {
        if (TRINKET_IDS.has(ev.afterId)) {
          trinket = ev.afterId;
        } else if (bag.length < 6) {
          bag.push(ev.afterId);
        }
      }
    }
  }

  const slots = Array.from({ length: 6 }, (_, i) => bag[i] ?? 0);
  slots.push(trinket);
  return slots;
}

export function computeSnapshotAtTime(
  review: MatchReviewResponse,
  series: ChartPoint[],
  timestampMs: number,
  selectedEventId: string | null = null,
): MatchSnapshotAtTime {
  const focusTeamId = resolveFocusTeamId(review);
  const enemyTeamId = focusTeamId === 100 ? 200 : 100;
  const durationMs = Math.max(review.gameDuration * 1000, 1);
  const clampedMs = Math.max(0, Math.min(timestampMs, durationMs));
  const isNearEnd = clampedMs >= durationMs - 15_000;

  // 1. Interpolate win probability & cumulative contribution
  let focusWinProb =
    focusTeamId === 100
      ? (review.analytics?.initialBlueWinRate ?? 50)
      : Number((100 - (review.analytics?.initialBlueWinRate ?? 50)).toFixed(1));
  let focusImpactCumulative = 0;

  if (series.length > 0) {
    let prev = series[0]!;
    let next = series[series.length - 1]!;
    for (const pt of series) {
      if (pt.timestampMs <= clampedMs) prev = pt;
      if (pt.timestampMs >= clampedMs) {
        next = pt;
        break;
      }
    }
    if (next.timestampMs === prev.timestampMs) {
      focusWinProb = prev.focusWinProb;
      focusImpactCumulative = prev.focusImpactCumulative;
    } else {
      const ratio =
        (clampedMs - prev.timestampMs) / (next.timestampMs - prev.timestampMs);
      focusWinProb = Number(
        (prev.focusWinProb + (next.focusWinProb - prev.focusWinProb) * ratio).toFixed(1),
      );
      focusImpactCumulative = Number(
        (
          prev.focusImpactCumulative +
          (next.focusImpactCumulative - prev.focusImpactCumulative) * ratio
        ).toFixed(1),
      );
    }
  }

  // 2. Surrounding participantFrames for level/gold/cs/position interpolation
  const pFrames = review.timeline?.participantFrames ?? [];
  let pfPrev = pFrames[0] ?? null;
  let pfNext = pFrames[pFrames.length - 1] ?? null;
  for (const pf of pFrames) {
    if (pf.timestampMs <= clampedMs) pfPrev = pf;
    if (pf.timestampMs >= clampedMs) {
      pfNext = pf;
      break;
    }
  }
  const pfRatio =
    pfPrev && pfNext && pfNext.timestampMs > pfPrev.timestampMs
      ? (clampedMs - pfPrev.timestampMs) / (pfNext.timestampMs - pfPrev.timestampMs)
      : 0;

  // 3. K/D/A & recent death timers from killEvents up to clampedMs
  const killsByPid = new Map<number, number>();
  const deathsByPid = new Map<number, number>();
  const assistsByPid = new Map<number, number>();
  const lastDeathMsByPid = new Map<number, number>();

  const killEvents = review.timeline?.killEvents ?? [];
  const useKillEvents = killEvents.length > 0 && !isNearEnd;
  if (useKillEvents) {
    for (const ev of killEvents) {
      if (ev.timestampMs > clampedMs) break;
      if (ev.killerId) {
        killsByPid.set(ev.killerId, (killsByPid.get(ev.killerId) ?? 0) + 1);
      }
      if (ev.victimId) {
        deathsByPid.set(ev.victimId, (deathsByPid.get(ev.victimId) ?? 0) + 1);
        lastDeathMsByPid.set(ev.victimId, ev.timestampMs);
      }
      for (const aid of ev.assistingParticipantIds) {
        assistsByPid.set(aid, (assistsByPid.get(aid) ?? 0) + 1);
      }
    }
  }

  const minutesElapsed = Math.max(clampedMs / 60_000, 1 / 60);

  const buildPlayerSnap = (p: ReviewParticipant): PlayerSnapshot => {
    const pidKey = p.participantId !== null ? String(p.participantId) : "";
    const s1 = pidKey && pfPrev ? pfPrev.participants[pidKey] : undefined;
    const s2 = pidKey && pfNext ? pfNext.participants[pidKey] : undefined;

    const level = s1
      ? Math.round(s1.level + ((s2?.level ?? s1.level) - s1.level) * pfRatio)
      : 18;
    const gold = isNearEnd
      ? p.goldEarned
      : s1
        ? Math.round(s1.gold + ((s2?.gold ?? s1.gold) - s1.gold) * pfRatio)
        : p.goldEarned;
    const cs = isNearEnd
      ? p.csTotal
      : s1
        ? Math.round(s1.cs + ((s2?.cs ?? s1.cs) - s1.cs) * pfRatio)
        : p.csTotal;

    const x =
      s1 && s1.x !== null && s1.x !== undefined
        ? Math.round(
            s1.x +
              (((s2?.x ?? s1.x) - s1.x) * pfRatio),
          )
        : null;
    const y =
      s1 && s1.y !== null && s1.y !== undefined
        ? Math.round(
            s1.y +
              (((s2?.y ?? s1.y) - s1.y) * pfRatio),
          )
        : null;

    const kills =
      useKillEvents && p.participantId !== null
        ? (killsByPid.get(p.participantId) ?? 0)
        : p.kills;
    const deaths =
      useKillEvents && p.participantId !== null
        ? (deathsByPid.get(p.participantId) ?? 0)
        : p.deaths;
    const assists =
      useKillEvents && p.participantId !== null
        ? (assistsByPid.get(p.participantId) ?? 0)
        : p.assists;
    const kda = Number(((kills + assists) / Math.max(deaths, 1)).toFixed(2));
    const csPerMin = Number(
      (cs / (isNearEnd ? Math.max(review.gameDuration / 60, 1) : minutesElapsed)).toFixed(2),
    );

    const lastDeath =
      p.participantId !== null ? lastDeathMsByPid.get(p.participantId) : undefined;
    const estimatedRespawnMs = Math.min(55_000, (10 + level * 2.2) * 1000);
    const remainingDeathMs =
      lastDeath !== undefined ? lastDeath + estimatedRespawnMs - clampedMs : 0;

    return {
      participant: p,
      level,
      gold,
      cs,
      csPerMin,
      kills,
      deaths,
      assists,
      kda,
      items: reconstructItemsAtTime(p, review, clampedMs, isNearEnd),
      x,
      y,
      isDead: remainingDeathMs > 0,
      deathTimerSec: remainingDeathMs > 0 ? Math.ceil(remainingDeathMs / 1000) : 0,
    };
  };

  const yourTeamPlayers = review.participants
    .filter((p) => p.teamId === focusTeamId)
    .map(buildPlayerSnap);
  const enemyTeamPlayers = review.participants
    .filter((p) => p.teamId === enemyTeamId)
    .map(buildPlayerSnap);

  // 4. Team objectives at clampedMs
  const computeTeamObj = (
    teamId: number,
    players: PlayerSnapshot[],
  ): TeamObjectivesSnapshot => {
    const teamMeta = review.teams.find((t) => t.teamId === teamId);
    const totalGold = players.reduce((acc, pl) => acc + pl.gold, 0);
    const totalKills = players.reduce((acc, pl) => acc + pl.kills, 0);

    if (isNearEnd || !review.timeline?.keyEvents?.length) {
      return {
        kills: isNearEnd && teamMeta ? teamMeta.kills : totalKills,
        gold: totalGold,
        towers: teamMeta?.towers ?? 0,
        dragons: teamMeta?.dragons ?? 0,
        barons: teamMeta?.barons ?? 0,
        heralds: (teamMeta?.heralds ?? 0) + (teamMeta?.voidGrubs ?? 0),
      };
    }

    let towers = 0;
    let dragons = 0;
    let barons = 0;
    let heralds = 0;
    for (const ev of review.timeline.keyEvents) {
      if (ev.timestampMs > clampedMs) break;
      const killerTeam =
        ev.killerTeamId ??
        (ev.type === "BUILDING_KILL" && ev.teamId
          ? ev.teamId === 100
            ? 200
            : 100
          : null);
      if (killerTeam !== teamId) continue;
      if (ev.type === "BUILDING_KILL" && ev.buildingType === "TOWER_BUILDING") {
        towers += 1;
      } else if (ev.type === "ELITE_MONSTER_KILL") {
        const mType = (ev.monsterType || "").toUpperCase();
        if (mType === "DRAGON") dragons += 1;
        else if (mType === "BARON_NASHOR") barons += 1;
        else if (mType === "RIFTHERALD" || mType === "HORDE") heralds += 1;
      }
    }

    return { kills: totalKills, gold: totalGold, towers, dragons, barons, heralds };
  };

  // 5. Active/nearest event
  const events = review.analytics?.eventTimeline ?? [];
  let nearestEvent: AnalyticsEventPoint | null = null;
  if (selectedEventId) {
    nearestEvent = events.find((e) => e.id === selectedEventId) ?? null;
  }
  if (!nearestEvent && events.length > 0) {
    let bestDiff = Infinity;
    for (const ev of events) {
      const diff = Math.abs(ev.timestampMs - clampedMs);
      if (diff < bestDiff) {
        bestDiff = diff;
        nearestEvent = ev;
      }
    }
  }

  return {
    timestampMs: clampedMs,
    focusTeamId,
    focusWinProb,
    enemyWinProb: Number((100 - focusWinProb).toFixed(1)),
    focusImpactCumulative,
    yourTeamPlayers,
    enemyTeamPlayers,
    yourTeamStats: computeTeamObj(focusTeamId, yourTeamPlayers),
    enemyTeamStats: computeTeamObj(enemyTeamId, enemyTeamPlayers),
    nearestEvent,
  };
}
