export interface ValidationFieldError {
  field: string;
  code: string;
  message: string;
}

export interface ProblemDetails {
  type?: string;
  title: string;
  status: number;
  detail: string;
  instance?: string;
  traceId?: string;
  code?: string;
  retryAfterSeconds?: number;
  errors?: ValidationFieldError[];
}

export interface PlayerProfile {
  puuid: string;
  region: string;
  gameName: string;
  tagLine: string;
  riotId: string;
  profileIconId: number | null;
  summonerLevel: number | null;
  soloTier: string | null;
  soloRank: string | null;
  soloLp: number;
  soloWins: number;
  soloLosses: number;
  soloWinRate: number | null;
  lastSyncedAt: string | null;
  updatedAt: string | null;
  canSync: boolean;
  cooldownRemainingSec: number;
}

export interface MatchParticipantMini {
  puuid: string;
  teamId: number;
  championId: number;
  teamPosition: string | null;
  riotId: string | null;
}

export interface MatchPlayerStats {
  puuid: string;
  riotId: string | null;
  teamId: number;
  teamPosition: string | null;
  championId: number;
  win: boolean;
  kills: number;
  deaths: number;
  assists: number;
  kda: number;
  csTotal: number;
  csPerMin: number;
  goldEarned: number;
  damageToChamps: number;
  visionScore: number;
  items: number[];
  spells: number[];
  keystoneId: number | null;
}

export interface MatchListItem {
  matchId: string;
  queueId: number;
  gameCreation: number;
  gameDuration: number;
  patch: string;
  player: MatchPlayerStats;
  participants: MatchParticipantMini[];
}

export interface MatchSummaryStats {
  games: number;
  wins: number;
  losses: number;
  winRate: number;
  avgKda: number;
  avgCsPerMin: number;
}

export interface CursorPagination {
  limit: number;
  nextCursor: string | null;
  hasMore: boolean;
}

export interface MatchHistoryResponse {
  data: MatchListItem[];
  summary: MatchSummaryStats;
  pagination: CursorPagination;
}

export type SyncJobStatus = "queued" | "started" | "finished" | "failed";

export interface SyncJobResult {
  fetchedMatches?: number;
  newMatches?: number;
  skippedMatches?: number;
  [key: string]: unknown;
}

export interface SyncJob {
  jobId: string;
  status: SyncJobStatus;
  puuid: string;
  region: string;
  count: number;
  queueId: number | null;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  result: SyncJobResult | null;
  error: string | null;
}

export interface StaticChampion {
  id: number;
  alias: string;
  name: string;
  title?: string | null;
  imageUrl: string;
}

export interface StaticItem {
  id: number;
  name: string | null;
  gold: number | null;
  imageUrl: string;
}

export interface StaticRune {
  id: number;
  name: string;
  type: string;
  styleId: number;
  imageUrl: string;
}

export interface StaticSpell {
  id: number;
  alias: string;
  name: string;
  imageUrl: string;
}

export interface StaticCatalogResponse {
  patch: string;
  lang: string;
  champions: Record<string, StaticChampion>;
  items: Record<string, StaticItem>;
  runes: Record<string, StaticRune>;
  spells: Record<string, StaticSpell>;
}

export interface ReviewTeam {
  teamId: number;
  win: boolean;
  kills: number;
  barons: number;
  dragons: number;
  heralds: number;
  voidGrubs: number;
  towers: number;
  inhibitors: number;
  bans: number[];
}

export interface ReviewParticipant extends MatchPlayerStats {
  isFocus: boolean;
  participantId: number | null;
  itemPurchases: Array<{ timestampMs: number; itemId: number }>;
}

export interface TimelineFrameSummary {
  minute: number;
  timestampMs?: number;
  blueGold?: number;
  redGold?: number;
  blueGoldDiff: number;
  blueXp?: number;
  redXp?: number;
  blueXpDiff: number;
}

export interface TimelineParticipantState {
  gold: number;
  level: number;
  cs: number;
  x: number | null;
  y: number | null;
}

export interface TimelineParticipantFrame {
  minute: number;
  timestampMs: number;
  participants: Record<string, TimelineParticipantState>;
}

export interface TimelineKeyEvent {
  timestampMs: number;
  type: string;
  killerId?: number | null;
  assistingParticipantIds?: number[];
  killerTeamId?: number | null;
  teamId?: number | null;
  monsterType?: string | null;
  monsterSubType?: string | null;
  buildingType?: string | null;
  laneType?: string | null;
  towerType?: string | null;
  position?: { x: number; y: number } | null;
}

export interface TimelineItemEvent {
  timestampMs: number;
  type: string;
  participantId?: number | null;
  itemId?: number | null;
  beforeId?: number | null;
  afterId?: number | null;
}

export interface TimelineKillEvent {
  timestampMs: number;
  killerId: number | null;
  victimId: number | null;
  assistingParticipantIds: number[];
  position?: { x: number; y: number } | null;
}

export interface AnalyticsWinProbFrame {
  minute: number;
  blueWinProb: number;
  focusWinProb: number;
  focusImpactDelta: number;
  focusImpactCumulative: number;
}

export interface AnalyticsEventPoint {
  id: string;
  timestampMs: number;
  minute: number;
  kind: string;
  blueWinProb: number;
  focusWinProb: number;
  probDelta: number;
  focusImpactDelta: number;
  focusImpactCumulative: number;
  killerTeamId: number | null;
  killerChampionId: number | null;
  victimChampionId: number | null;
  assistChampionIds: number[];
  position?: { x: number; y: number } | null;
}

export interface AnalyticsHighlight {
  pointId: string;
  timestampMs: number;
  kind: string;
  label: string;
  probDelta: number;
  focusWinProb: number;
}

export interface AnalyticsPlayerContribution {
  puuid: string;
  riotId?: string | null;
  teamId: number;
  teamPosition?: string | null;
  championId?: number;
  isFocus?: boolean;
  totalImpact: number;
  combatImpact: number;
  objectiveImpact: number;
  laningImpact: number;
}

export interface MatchReviewResponse {
  matchId: string;
  region: string;
  queueId: number;
  gameCreation: number;
  gameDuration: number;
  patch: string;
  focusPuuid: string | null;
  teams: ReviewTeam[];
  participants: ReviewParticipant[];
  timeline: {
    intervalMs: number;
    frames: TimelineFrameSummary[];
    keyEvents: TimelineKeyEvent[];
    participantFrames: TimelineParticipantFrame[];
    itemEvents: TimelineItemEvent[];
    killEvents: TimelineKillEvent[];
  } | null;
  analytics: {
    modelSource: string;
    initialBlueWinRate: number;
    laneMatchups: Array<{
      position: string;
      blueChampionId: number;
      redChampionId: number;
      blueWinRate: number;
      games: number;
    }>;
    winProbabilityFrames: AnalyticsWinProbFrame[];
    eventTimeline: AnalyticsEventPoint[];
    highlights: AnalyticsHighlight[];
    playerContributions: AnalyticsPlayerContribution[];
  } | null;
}
