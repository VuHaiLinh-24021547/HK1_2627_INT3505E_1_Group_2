import type {
  MatchHistoryResponse,
  MatchReviewResponse,
  PlayerProfile,
  ProblemDetails,
  StaticCatalogResponse,
  SyncJob,
} from "@/types/api";

export class ApiClientError extends Error {
  public readonly problem: ProblemDetails;

  constructor(problem: ProblemDetails) {
    super(problem.detail || problem.title);
    this.name = "ApiClientError";
    this.problem = problem;
  }
}

async function parseErrorResponse(res: Response): Promise<ProblemDetails> {
  const retryAfterHeader = res.headers.get("Retry-After");
  const traceIdHeader = res.headers.get("X-Trace-Id") ?? undefined;
  try {
    const json = (await res.json()) as Partial<ProblemDetails>;
    const retryAfterSeconds =
      typeof json.retryAfterSeconds === "number"
        ? json.retryAfterSeconds
        : retryAfterHeader
          ? Number.parseInt(retryAfterHeader, 10)
          : undefined;
    return {
      type: json.type,
      title: json.title || res.statusText || "Request Failed",
      status: json.status ?? res.status,
      detail: json.detail || `Yêu cầu thất bại với mã HTTP ${res.status}.`,
      instance: json.instance,
      traceId: json.traceId || traceIdHeader,
      code: json.code,
      retryAfterSeconds: Number.isFinite(retryAfterSeconds) ? retryAfterSeconds : undefined,
      errors: json.errors,
    };
  } catch {
    return {
      title: res.statusText || "Request Failed",
      status: res.status,
      detail: `Yêu cầu thất bại với mã HTTP ${res.status}.`,
      traceId: traceIdHeader,
      retryAfterSeconds: retryAfterHeader ? Number.parseInt(retryAfterHeader, 10) : undefined,
    };
  }
}

async function bffRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api/lol/${path}`, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });

  if (!res.ok) {
    throw new ApiClientError(await parseErrorResponse(res));
  }

  return (await res.json()) as T;
}

export async function fetchPlayerProfile(
  region: string,
  gameName: string,
  tagLine: string,
): Promise<PlayerProfile> {
  const r = encodeURIComponent(region.trim().toLowerCase());
  const g = encodeURIComponent(gameName.trim());
  const t = encodeURIComponent(tagLine.trim());
  return bffRequest<PlayerProfile>(`regions/${r}/players/${g}/${t}`);
}

export interface FetchMatchesParams {
  limit?: number;
  cursor?: string | null;
  queueId?: number | null;
  championId?: number | null;
}

export async function fetchPlayerMatches(
  puuid: string,
  params: FetchMatchesParams = {},
): Promise<MatchHistoryResponse> {
  const search = new URLSearchParams();
  if (params.limit) search.set("limit", String(params.limit));
  if (params.cursor) search.set("cursor", params.cursor);
  if (params.queueId !== null && params.queueId !== undefined) {
    search.set("queueId", String(params.queueId));
  }
  if (params.championId !== null && params.championId !== undefined) {
    search.set("championId", String(params.championId));
  }
  const qs = search.toString();
  const encodedPuuid = encodeURIComponent(puuid);
  return bffRequest<MatchHistoryResponse>(
    `players/${encodedPuuid}/matches${qs ? `?${qs}` : ""}`,
  );
}

export interface CreateSyncJobPayload {
  region?: string;
  count?: number;
  queueId?: number;
}

export async function createSyncJob(
  puuid: string,
  payload: CreateSyncJobPayload,
  idempotencyKey: string,
): Promise<{ job: SyncJob; replayed: boolean }> {
  const encodedPuuid = encodeURIComponent(puuid);
  const res = await fetch(`/api/lol/players/${encodedPuuid}/sync-jobs`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify(payload),
    cache: "no-store",
  });

  if (!res.ok) {
    throw new ApiClientError(await parseErrorResponse(res));
  }

  const job = (await res.json()) as SyncJob;
  const replayed = res.headers.get("Idempotent-Replayed")?.toLowerCase() === "true";
  return { job, replayed };
}

export async function fetchSyncJob(jobId: string): Promise<SyncJob> {
  return bffRequest<SyncJob>(`sync-jobs/${encodeURIComponent(jobId)}`);
}

export async function fetchStaticCatalog(
  patch = "latest",
  lang = "vi_VN",
): Promise<StaticCatalogResponse> {
  const qs = new URLSearchParams({ lang });
  return bffRequest<StaticCatalogResponse>(
    `static-catalogs/${encodeURIComponent(patch)}?${qs.toString()}`,
  );
}

export async function fetchMatchReview(
  matchId: string,
  focusPuuid?: string | null,
  region?: string | null,
): Promise<MatchReviewResponse> {
  const qs = new URLSearchParams();
  if (focusPuuid) qs.set("focusPuuid", focusPuuid);
  if (region) qs.set("region", region);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return bffRequest<MatchReviewResponse>(
    `matches/${encodeURIComponent(matchId)}/review${suffix}`,
  );
}
