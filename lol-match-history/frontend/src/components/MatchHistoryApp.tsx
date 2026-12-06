"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  Database,
  Loader2,
  Swords,
} from "lucide-react";

import {
  ApiClientError,
  createSyncJob,
  fetchPlayerMatches,
  fetchPlayerProfile,
  fetchStaticCatalog,
  fetchSyncJob,
} from "@/lib/api-client";
import type {
  MatchHistoryResponse,
  PlayerProfile,
  ProblemDetails,
  StaticCatalogResponse,
  SyncJob,
} from "@/types/api";
import { MatchCard } from "@/components/MatchCard";
import { MatchFiltersBar } from "@/components/MatchFiltersBar";
import { PlayerProfileCard } from "@/components/PlayerProfileCard";
import { RiotIdSearchBar } from "@/components/RiotIdSearchBar";

function generateUuidV4(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export function MatchHistoryApp() {
  const router = useRouter();
  const searchParams = useSearchParams();

  const urlRegion = searchParams.get("region") || "vn2";
  const urlGameName = searchParams.get("gameName") || "";
  const urlTagLine = searchParams.get("tagLine") || "";
  const initialRiotId =
    urlGameName && urlTagLine ? `${urlGameName}#${urlTagLine}` : "";

  const [catalog, setCatalog] = useState<StaticCatalogResponse | null>(null);
  const [profile, setProfile] = useState<PlayerProfile | null>(null);
  const [history, setHistory] = useState<MatchHistoryResponse | null>(null);

  const [profileLoading, setProfileLoading] = useState(false);
  const [matchesLoading, setMatchesLoading] = useState(false);
  const [error, setError] = useState<ProblemDetails | null>(null);

  const [queueId, setQueueId] = useState<number | null>(null);
  const [championId, setChampionId] = useState<number | null>(null);
  const [limit, setLimit] = useState<number>(10);
  const [cursorStack, setCursorStack] = useState<Array<string | null>>([null]);
  const [pageIndex, setPageIndex] = useState<number>(0);

  const [cooldownSec, setCooldownSec] = useState<number>(0);
  const [syncing, setSyncing] = useState<boolean>(false);
  const [activeJob, setActiveJob] = useState<SyncJob | null>(null);
  const [syncMessage, setSyncMessage] = useState<string | null>(null);
  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchStaticCatalog("latest", "vi_VN")
      .then((data) => {
        if (!cancelled) setCatalog(data);
      })
      .catch(() => {
        // Static catalog is optional; cards still show numeric IDs if unavailable
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (cooldownSec <= 0) return;
    const timer = setInterval(() => {
      setCooldownSec((prev) => (prev > 1 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, [cooldownSec]);

  useEffect(() => {
    return () => {
      if (pollTimerRef.current) {
        clearTimeout(pollTimerRef.current);
      }
    };
  }, []);

  const loadMatchesPage = useCallback(
    async (
      puuid: string,
      opts: {
        cursor: string | null;
        limit: number;
        queueId: number | null;
        championId: number | null;
      },
    ) => {
      setMatchesLoading(true);
      setError(null);
      try {
        const res = await fetchPlayerMatches(puuid, opts);
        setHistory(res);
      } catch (err) {
        if (err instanceof ApiClientError) {
          setError(err.problem);
        } else {
          setError({
            title: "Lỗi tải lịch sử đấu",
            status: 500,
            detail: "Không thể tải danh sách trận đấu từ BFF Proxy. Kiểm tra kết nối tới Flask backend.",
          });
        }
      } finally {
        setMatchesLoading(false);
      }
    },
    [],
  );

  const loadPlayerAndMatches = useCallback(
    async (region: string, gameName: string, tagLine: string) => {
      if (pollTimerRef.current) {
        clearTimeout(pollTimerRef.current);
        pollTimerRef.current = null;
      }

      setProfileLoading(true);
      setError(null);
      setActiveJob(null);
      setSyncMessage(null);

      try {
        const fetchedProfile = await fetchPlayerProfile(region, gameName, tagLine);
        setProfile(fetchedProfile);
        setCooldownSec(
          fetchedProfile.canSync ? 0 : Math.max(0, fetchedProfile.cooldownRemainingSec),
        );
        setQueueId(null);
        setChampionId(null);
        setCursorStack([null]);
        setPageIndex(0);

        await loadMatchesPage(fetchedProfile.puuid, {
          cursor: null,
          limit,
          queueId: null,
          championId: null,
        });
      } catch (err) {
        setProfile(null);
        setHistory(null);
        if (err instanceof ApiClientError) {
          setError(err.problem);
        } else {
          setError({
            title: "Lỗi kết nối",
            status: 502,
            detail: "Không thể kết nối tới Next.js BFF Proxy (/api/lol/*). Đảm bảo Flask server đang chạy.",
          });
        }
      } finally {
        setProfileLoading(false);
      }
    },
    [limit, loadMatchesPage],
  );

  useEffect(() => {
    if (urlGameName && urlTagLine) {
      void loadPlayerAndMatches(urlRegion, urlGameName, urlTagLine);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlRegion, urlGameName, urlTagLine]);

  function handleSearch(region: string, gameName: string, tagLine: string) {
    const qs = new URLSearchParams({
      region: region.toLowerCase(),
      gameName,
      tagLine,
    });
    router.push(`/?${qs.toString()}`);
  }

  function handleSelectOtherPlayer(riotId: string) {
    const hashIdx = riotId.lastIndexOf("#");
    if (hashIdx <= 0 || !profile) return;
    const g = riotId.slice(0, hashIdx).trim();
    const t = riotId.slice(hashIdx + 1).trim();
    if (!g || !t) return;
    handleSearch(profile.region, g, t);
  }

  function applyFilters(next: {
    queueId: number | null;
    championId: number | null;
    limit: number;
  }) {
    setQueueId(next.queueId);
    setChampionId(next.championId);
    setLimit(next.limit);
    setCursorStack([null]);
    setPageIndex(0);

    if (profile) {
      void loadMatchesPage(profile.puuid, {
        cursor: null,
        limit: next.limit,
        queueId: next.queueId,
        championId: next.championId,
      });
    }
  }

  function handleNextPage() {
    if (!profile || !history?.pagination.hasMore || !history.pagination.nextCursor) {
      return;
    }
    const nextCursor = history.pagination.nextCursor;
    const nextIndex = pageIndex + 1;
    setCursorStack((prev) => {
      const updated = prev.slice(0, nextIndex);
      updated.push(nextCursor);
      return updated;
    });
    setPageIndex(nextIndex);
    void loadMatchesPage(profile.puuid, {
      cursor: nextCursor,
      limit,
      queueId,
      championId,
    });
  }

  function handlePrevPage() {
    if (!profile || pageIndex <= 0) return;
    const prevIndex = pageIndex - 1;
    const prevCursor = cursorStack[prevIndex] ?? null;
    setPageIndex(prevIndex);
    void loadMatchesPage(profile.puuid, {
      cursor: prevCursor,
      limit,
      queueId,
      championId,
    });
  }

  const pollSyncJob = useCallback(
    async (jobId: string, currentProfile: PlayerProfile, attempt = 0) => {
      try {
        const job = await fetchSyncJob(jobId);
        setActiveJob(job);

        if (job.status === "finished") {
          const newCount = job.result?.newMatches;
          setSyncMessage(
            typeof newCount === "number"
              ? `Đồng bộ hoàn tất: đã thêm ${newCount} trận đấu mới.`
              : "Đồng bộ hoàn tất.",
          );
          try {
            const refreshed = await fetchPlayerProfile(
              currentProfile.region,
              currentProfile.gameName,
              currentProfile.tagLine,
            );
            setProfile(refreshed);
            setCooldownSec(
              refreshed.canSync ? 0 : Math.max(0, refreshed.cooldownRemainingSec),
            );
          } catch {
            // Keep existing profile on minor refresh failure
          }
          setCursorStack([null]);
          setPageIndex(0);
          await loadMatchesPage(currentProfile.puuid, {
            cursor: null,
            limit,
            queueId,
            championId,
          });
          return;
        }

        if (job.status === "failed") {
          setSyncMessage(job.error || "Tác vụ đồng bộ thất bại.");
          return;
        }

        if (attempt < 30) {
          pollTimerRef.current = setTimeout(() => {
            void pollSyncJob(jobId, currentProfile, attempt + 1);
          }, 1500);
        } else {
          setSyncMessage("Tác vụ đồng bộ đang chạy nền. Hãy tải lại sau ít giây.");
        }
      } catch (err) {
        if (err instanceof ApiClientError) {
          setSyncMessage(`Không thể kiểm tra trạng thái job: ${err.problem.detail}`);
        }
      }
    },
    [championId, limit, loadMatchesPage, queueId],
  );

  async function handleSync() {
    if (!profile || syncing || cooldownSec > 0) return;

    setSyncing(true);
    setError(null);
    setSyncMessage(null);

    try {
      const idemKey = generateUuidV4();
      const { job, replayed } = await createSyncJob(
        profile.puuid,
        {
          region: profile.region,
          count: 20,
          ...(queueId !== null ? { queueId } : {}),
        },
        idemKey,
      );

      setActiveJob(job);
      setCooldownSec(120);
      setSyncMessage(
        replayed
          ? "Yêu cầu đồng bộ trùng khớp (Idempotent-Replayed)."
          : "Đã tạo tác vụ đồng bộ (202 Accepted). Đang xử lý...",
      );

      if (job.status === "finished" || job.status === "failed") {
        void pollSyncJob(job.jobId, profile, 0);
      } else {
        pollTimerRef.current = setTimeout(() => {
          void pollSyncJob(job.jobId, profile, 1);
        }, 1000);
      }
    } catch (err) {
      if (err instanceof ApiClientError) {
        if (err.problem.status === 429 && err.problem.retryAfterSeconds) {
          setCooldownSec(err.problem.retryAfterSeconds);
        }
        setError(err.problem);
      } else {
        setError({
          title: "Đồng bộ thất bại",
          status: 500,
          detail: "Không thể gửi yêu cầu đồng bộ tới máy chủ.",
        });
      }
    } finally {
      setSyncing(false);
    }
  }

  return (
    <div className="space-y-5">
      <RiotIdSearchBar
        key={`${urlRegion}:${initialRiotId}`}
        initialRegion={urlRegion}
        initialRiotId={initialRiotId}
        loading={profileLoading}
        onSearch={handleSearch}
      />

      {/* Actionable RFC 9457 Error Alert */}
      {error && (
        <div
          role="alert"
          className="rounded-lg border border-[#F43F5E]/40 bg-[#F43F5E]/10 p-4 text-sm text-[#ECEFF4]"
        >
          <div className="flex items-start gap-3">
            <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-[#F43F5E]" />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2 font-semibold">
                <span>
                  HTTP {error.status} — {error.title}
                </span>
                {error.code && (
                  <code className="rounded bg-[#F43F5E]/20 px-1.5 py-0.5 font-mono text-xs text-[#FDA4AF]">
                    {error.code}
                  </code>
                )}
              </div>
              <p className="mt-1 text-xs text-[#D8DEE9]">{error.detail}</p>
              {error.status === 401 && (
                <p className="mt-1.5 text-xs text-[#E2C078]">
                  Gợi ý: Nhấn nút Đăng nhập Google OAuth ở thanh tiêu đề để xác thực trước khi tra cứu.
                </p>
              )}
              {error.traceId && (
                <p className="mt-1.5 font-mono text-[11px] text-[#8A94A6]">
                  traceId: {error.traceId}
                </p>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Specific Loading State */}
      {profileLoading && (
        <div className="flex items-center justify-center gap-3 rounded-lg border border-[#232A31] bg-[#111519] py-14 text-sm text-[#9BA5B4]">
          <Loader2 className="h-5 w-5 animate-spin text-[#E2C078]" />
          Đang tra cứu hồ sơ người chơi và tải lịch sử đấu...
        </div>
      )}

      {/* Actionable First-Run Empty State */}
      {!profileLoading && !profile && !error && (
        <section className="rounded-lg border border-dashed border-[#262D35] bg-[#111519] px-6 py-12 text-center">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-md border border-[#2D353F] bg-[#171C21] text-[#E2C078]">
            <Swords className="h-5 w-5" />
          </div>
          <h2 className="mt-4 text-base font-semibold text-[#ECEFF4]">
            Chưa chọn người chơi nào
          </h2>
          <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-[#8A94A6]">
            Nhập Riot ID theo định dạng <code className="text-[#E2C078]">GameName#TagLine</code> ở ô tìm kiếm phía trên để xem hồ sơ và lịch sử đấu.
          </p>
        </section>
      )}

      {/* Profile + Filters + Match List */}
      {profile && !profileLoading && (
        <>
          <PlayerProfileCard
            profile={profile}
            catalogPatch={catalog?.patch || "15.10.1"}
            cooldownSec={cooldownSec}
            syncing={syncing}
            activeJob={activeJob}
            syncMessage={syncMessage}
            onSync={handleSync}
          />

          <MatchFiltersBar
            queueId={queueId}
            championId={championId}
            limit={limit}
            champions={catalog?.champions || {}}
            summary={history?.summary || null}
            loading={matchesLoading}
            onQueueChange={(nextQueue) =>
              applyFilters({ queueId: nextQueue, championId, limit })
            }
            onChampionChange={(nextChamp) =>
              applyFilters({ queueId, championId: nextChamp, limit })
            }
            onLimitChange={(nextLimit) =>
              applyFilters({ queueId, championId, limit: nextLimit })
            }
            onReset={() => applyFilters({ queueId: null, championId: null, limit })}
          />

          <section className="space-y-2.5">
            {matchesLoading ? (
              <div className="flex items-center justify-center gap-3 rounded-lg border border-[#232A31] bg-[#111519] py-14 text-sm text-[#9BA5B4]">
                <Loader2 className="h-5 w-5 animate-spin text-[#E2C078]" />
                Đang tải trang lịch sử đấu...
              </div>
            ) : history && history.data.length > 0 ? (
              history.data.map((match) => (
                <MatchCard
                  key={match.matchId}
                  match={match}
                  region={profile.region}
                  catalog={catalog}
                  onSelectRiotId={handleSelectOtherPlayer}
                />
              ))
            ) : (
              <div className="rounded-lg border border-[#232A31] bg-[#111519] px-6 py-12 text-center">
                <Database className="mx-auto h-7 w-7 text-[#687385]" />
                <p className="mt-3 text-sm font-medium text-[#ECEFF4]">
                  Không có trận đấu nào khớp bộ lọc hiện tại.
                </p>
                <p className="mt-1 text-xs text-[#8A94A6]">
                  Xóa bộ lọc hoặc nhấn Đồng bộ trận mới để tải thêm dữ liệu.
                </p>
              </div>
            )}
          </section>

          {history && (
            <nav
              aria-label="Phân trang cursor lịch sử đấu"
              className="flex flex-col items-center justify-between gap-3 rounded-lg border border-[#232A31] bg-[#111519] px-5 py-3 sm:flex-row"
            >
              <div className="text-xs text-[#8A94A6]">
                Trang <strong className="font-mono text-[#ECEFF4]">{pageIndex + 1}</strong> • Hiển
                thị <strong className="font-mono text-[#ECEFF4]">{history.data.length}</strong> trận
                {!history.pagination.hasMore && " (Trang cuối)"}
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handlePrevPage}
                  disabled={pageIndex === 0 || matchesLoading}
                  className="inline-flex h-8 items-center gap-1 rounded-md border border-[#262D35] bg-[#171C21] px-3 text-xs font-medium text-[#ECEFF4] transition hover:border-[#3A4450] disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Trang trước
                </button>
                <button
                  type="button"
                  onClick={handleNextPage}
                  disabled={!history.pagination.hasMore || matchesLoading}
                  className="inline-flex h-8 items-center gap-1 rounded-md border border-[#2D353F] bg-[#171C21] px-3 text-xs font-semibold text-[#ECEFF4] transition hover:border-[#E2C078] hover:text-[#E2C078] disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Trang sau
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </nav>
          )}
        </>
      )}
    </div>
  );
}
