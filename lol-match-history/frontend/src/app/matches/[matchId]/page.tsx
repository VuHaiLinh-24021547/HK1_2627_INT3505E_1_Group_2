"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { AlertCircle, ArrowLeft, BarChart3, Loader2 } from "lucide-react";

import { EventFeedPanel } from "@/components/review/EventFeedPanel";
import { LaneMatchupsPanel } from "@/components/review/LaneMatchupsPanel";
import { SummonersRiftMinimap } from "@/components/review/SummonersRiftMinimap";
import { TeamSnapshotColumn } from "@/components/review/TeamSnapshotColumn";
import { WinProbChart } from "@/components/review/WinProbChart";
import {
  ApiClientError,
  fetchMatchReview,
  fetchStaticCatalog,
} from "@/lib/api-client";
import {
  formatDuration,
  formatRelativeTime,
  getQueueLabel,
} from "@/lib/lol-constants";
import {
  buildChartSeries,
  computeSnapshotAtTime,
  resolveFocusTeamId,
} from "@/lib/review-snapshot";
import type {
  AnalyticsPlayerContribution,
  MatchReviewResponse,
  ProblemDetails,
  StaticCatalogResponse,
} from "@/types/api";

export default function MatchReviewPage() {
  const params = useParams<{ matchId: string }>();
  const searchParams = useSearchParams();
  const matchId = params.matchId;
  const focusPuuid = searchParams.get("focusPuuid");
  const region = searchParams.get("region");

  const [review, setReview] = useState<MatchReviewResponse | null>(null);
  const [catalog, setCatalog] = useState<StaticCatalogResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ProblemDetails | null>(null);

  const [selectedTimeMs, setSelectedTimeMs] = useState<number>(0);
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);

    Promise.all([
      fetchMatchReview(matchId, focusPuuid, region),
      fetchStaticCatalog("latest", "vi_VN").catch(() => null),
    ])
      .then(([rev, cat]) => {
        if (cancelled) return;
        setReview(rev);
        setCatalog(cat);
        // Default to the biggest highlight moment (or end of match if none)
        const firstHighlight = rev.analytics?.highlights?.[0];
        if (firstHighlight) {
          setSelectedTimeMs(firstHighlight.timestampMs);
          setSelectedEventId(firstHighlight.pointId);
        } else {
          setSelectedTimeMs(rev.gameDuration * 1000);
          setSelectedEventId(null);
        }
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiClientError) {
          setError(err.problem);
        } else {
          setError({
            title: "Không thể tải dữ liệu phân tích",
            status: 502,
            detail: "Lỗi kết nối tới BFF Proxy /api/lol/matches/{matchId}/review.",
          });
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [matchId, focusPuuid, region]);

  const chartSeries = useMemo(
    () => (review ? buildChartSeries(review) : []),
    [review],
  );

  const snapshot = useMemo(() => {
    if (!review) return null;
    return computeSnapshotAtTime(review, chartSeries, selectedTimeMs, selectedEventId);
  }, [review, chartSeries, selectedTimeMs, selectedEventId]);

  const { contributionsByPuuid, mvpPuuid } = useMemo(() => {
    const map: Record<string, AnalyticsPlayerContribution> = {};
    let bestPuuid: string | null = null;
    let bestImpact = -Infinity;
    for (const c of review?.analytics?.playerContributions ?? []) {
      map[c.puuid] = c;
      if (c.totalImpact > bestImpact) {
        bestImpact = c.totalImpact;
        bestPuuid = c.puuid;
      }
    }
    return {
      contributionsByPuuid: map,
      mvpPuuid: bestImpact > 0 ? bestPuuid : null,
    };
  }, [review]);

  function handleSelectTime(tsMs: number, eventId: string | null = null) {
    setSelectedTimeMs(tsMs);
    setSelectedEventId(eventId);
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-3 rounded-2xl border border-zinc-800 bg-[#101316] py-24 text-sm text-zinc-300">
        <Loader2 className="h-5 w-5 animate-spin text-emerald-400" />
        Đang tải dữ liệu hậu trận & mô hình Win Probability ({matchId})...
      </div>
    );
  }

  if (error || !review || !snapshot) {
    return (
      <div className="space-y-4">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-sky-300 hover:text-sky-200"
        >
          <ArrowLeft className="h-4 w-4" />
          Quay lại lịch sử đấu
        </Link>

        <div className="rounded-2xl border border-rose-500/40 bg-rose-950/35 p-5 text-sm text-rose-100">
          <div className="flex items-start gap-3">
            <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />
            <div>
              <div className="font-semibold">
                HTTP {error?.status ?? 500} — {error?.title ?? "Lỗi"}
              </div>
              <p className="mt-1 text-rose-200/90">
                {error?.detail ?? "Không thể tải dữ liệu trận đấu."}
              </p>
              {error?.traceId && (
                <p className="mt-1 font-mono text-xs text-rose-300/70">
                  traceId: {error.traceId}
                </p>
              )}
            </div>
          </div>
        </div>
      </div>
    );
  }

  const focusTeamId = resolveFocusTeamId(review);
  const focusTeamMeta = review.teams.find((t) => t.teamId === focusTeamId);
  const isVictory = Boolean(focusTeamMeta?.win);

  return (
    <div className="space-y-5">
      {/* Top Header (Coachless Style) */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="mb-2">
            <Link
              href="/"
              className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-400 transition hover:text-zinc-100"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Quay lại lịch sử đấu
            </Link>
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-zinc-100 sm:text-3xl">
            {getQueueLabel(review.queueId)} -{" "}
            <span className={isVictory ? "text-emerald-400" : "text-rose-500"}>
              {isVictory ? "Victory" : "Defeat"}
            </span>
          </h1>
          <div className="mt-1 flex flex-wrap items-center gap-3 text-xs text-zinc-400">
            <span>{formatRelativeTime(review.gameCreation)}</span>
            <span>•</span>
            <span>{formatDuration(review.gameDuration)}</span>
            <span>•</span>
            <span>Patch {review.patch}</span>
            <span>•</span>
            <span className="font-mono text-zinc-500">{review.matchId}</span>
          </div>
        </div>

        {review.analytics && (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-[#101316] px-3 py-1.5 font-medium text-zinc-300">
              <BarChart3 className="h-3.5 w-3.5 text-emerald-400" />
              Model: <strong className="text-zinc-100">{review.analytics.modelSource}</strong>
              <span className="mx-1 text-zinc-600">|</span>
              Initial Blue WR:{" "}
              <strong className="text-emerald-300">
                {review.analytics.initialBlueWinRate.toFixed(1)}%
              </strong>
            </span>
          </div>
        )}
      </div>

      {/* Section 1: Interactive Win Probability Graph + Chronological Event Feed */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_290px]">
        <WinProbChart
          series={chartSeries}
          highlights={review.analytics?.highlights ?? []}
          durationSec={review.gameDuration}
          selectedTimeMs={snapshot.timestampMs}
          selectedEventId={selectedEventId}
          currentWinProb={snapshot.focusWinProb}
          currentContribution={snapshot.focusImpactCumulative}
          onSelectTime={handleSelectTime}
        />

        <EventFeedPanel
          events={review.analytics?.eventTimeline ?? []}
          durationSec={review.gameDuration}
          focusTeamId={focusTeamId}
          selectedTimeMs={snapshot.timestampMs}
          selectedEventId={selectedEventId}
          catalog={catalog}
          onSelectTime={handleSelectTime}
        />
      </div>

      {/* Section 2: Time-Synced 3-Column Snapshot (Your Team | Minimap | Enemy Team) */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[1fr_340px_1fr] xl:items-start">
        <TeamSnapshotColumn
          title="Your team"
          side="friendly"
          stats={snapshot.yourTeamStats}
          players={snapshot.yourTeamPlayers}
          catalog={catalog}
          contributionsByPuuid={contributionsByPuuid}
          mvpPuuid={mvpPuuid}
        />

        <SummonersRiftMinimap
          focusWinProb={snapshot.focusWinProb}
          enemyWinProb={snapshot.enemyWinProb}
          focusTeamId={focusTeamId}
          yourTeamPlayers={snapshot.yourTeamPlayers}
          enemyTeamPlayers={snapshot.enemyTeamPlayers}
          selectedTimeMs={snapshot.timestampMs}
          nearestEvent={snapshot.nearestEvent}
          keyEvents={review.timeline?.keyEvents ?? []}
          catalog={catalog}
        />

        <TeamSnapshotColumn
          title="Enemy team"
          side="enemy"
          stats={snapshot.enemyTeamStats}
          players={snapshot.enemyTeamPlayers}
          catalog={catalog}
          contributionsByPuuid={contributionsByPuuid}
          mvpPuuid={mvpPuuid}
        />
      </div>

      {/* Section 3: Pre-game 5-Lane Matchup Advantage Breakdown */}
      {review.analytics && review.analytics.laneMatchups.length > 0 && (
        <LaneMatchupsPanel
          matchups={review.analytics.laneMatchups}
          initialBlueWinRate={review.analytics.initialBlueWinRate}
          catalog={catalog}
        />
      )}
    </div>
  );
}
