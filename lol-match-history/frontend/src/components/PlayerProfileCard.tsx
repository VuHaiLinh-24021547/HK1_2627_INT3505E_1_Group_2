"use client";

import { AlertTriangle, CheckCircle2, Clock, RefreshCw, Trophy } from "lucide-react";

import {
  formatIsoDateTime,
  formatRank,
  getProfileIconUrl,
  getTierAccentClass,
} from "@/lib/lol-constants";
import type { PlayerProfile, SyncJob } from "@/types/api";

interface PlayerProfileCardProps {
  profile: PlayerProfile;
  catalogPatch: string;
  cooldownSec: number;
  syncing: boolean;
  activeJob: SyncJob | null;
  syncMessage: string | null;
  onSync: () => void;
}

export function PlayerProfileCard({
  profile,
  catalogPatch,
  cooldownSec,
  syncing,
  activeJob,
  syncMessage,
  onSync,
}: PlayerProfileCardProps) {
  const isCooldownActive = cooldownSec > 0;
  const isJobRunning =
    activeJob !== null && (activeJob.status === "queued" || activeJob.status === "started");
  const syncDisabled = syncing || isJobRunning || isCooldownActive;

  const totalSoloGames = profile.soloWins + profile.soloLosses;
  const tierAccent = getTierAccentClass(profile.soloTier);

  return (
    <section className="rounded-lg border border-[#232A31] bg-[#111519] p-5 sm:p-6">
      <div className="flex flex-col justify-between gap-5 lg:flex-row lg:items-center">
        {/* Identity */}
        <div className="flex items-center gap-4">
          <div className="relative shrink-0">
            <img
              src={getProfileIconUrl(catalogPatch, profile.profileIconId)}
              alt={profile.riotId}
              width={72}
              height={72}
              className="h-[72px] w-[72px] rounded-lg border border-[#2D353F] bg-[#0B0E11] object-cover"
            />
            {profile.summonerLevel !== null && (
              <span className="absolute -bottom-2 left-1/2 -translate-x-1/2 rounded border border-[#2D353F] bg-[#0B0E11] px-2 py-0.5 font-mono text-[11px] font-semibold text-[#E2C078]">
                {profile.summonerLevel}
              </span>
            )}
          </div>

          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="truncate text-2xl font-bold text-[#ECEFF4]">
                {profile.gameName}
                <span className="font-normal text-[#8A94A6]">#{profile.tagLine}</span>
              </h2>
              <span className="rounded border border-[#2D353F] bg-[#171C21] px-2 py-0.5 text-xs font-semibold uppercase text-[#D8DEE9]">
                {profile.region}
              </span>
            </div>

            <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[#8A94A6]">
              <span className="inline-flex items-center gap-1.5">
                <Clock className="h-3.5 w-3.5 text-[#687385]" />
                Đồng bộ gần nhất:{" "}
                <strong className="font-medium text-[#D8DEE9]">
                  {formatIsoDateTime(profile.lastSyncedAt)}
                </strong>
              </span>
              <span className="hidden truncate font-mono text-[11px] text-[#687385] sm:inline">
                {profile.puuid.slice(0, 18)}…
              </span>
            </div>
          </div>
        </div>

        {/* Ranked Solo/Duo + Sync Action */}
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
          <div className={`flex items-center gap-3 rounded-md border px-4 py-2.5 ${tierAccent}`}>
            <Trophy className="h-5 w-5 shrink-0" />
            <div>
              <div className="text-[11px] font-medium opacity-80">
                Xếp hạng Đơn/Đôi
              </div>
              <div className="text-sm font-bold">
                {formatRank(profile.soloTier, profile.soloRank)}
                {profile.soloTier && (
                  <span className="ml-1.5 font-mono font-semibold opacity-90">
                    {profile.soloLp} LP
                  </span>
                )}
              </div>
              <div className="mt-0.5 text-xs opacity-85">
                {totalSoloGames > 0 ? (
                  <>
                    {profile.soloWins}W - {profile.soloLosses}L
                    {profile.soloWinRate !== null && (
                      <span className="ml-1.5 font-mono font-semibold">
                        ({profile.soloWinRate.toFixed(1)}%)
                      </span>
                    )}
                  </>
                ) : (
                  "Chưa có dữ liệu xếp hạng"
                )}
              </div>
            </div>
          </div>

          <div className="flex flex-col items-stretch sm:items-end">
            <button
              type="button"
              onClick={onSync}
              disabled={syncDisabled}
              className={`inline-flex h-10 items-center justify-center gap-2 rounded-md px-4 text-sm font-semibold transition ${
                syncDisabled
                  ? "cursor-not-allowed border border-[#262D35] bg-[#171C21] text-[#687385]"
                  : "bg-[#2EE5A5] text-[#0B0E11] hover:bg-[#49ebb2]"
              }`}
            >
              <RefreshCw
                className={`h-4 w-4 ${syncing || isJobRunning ? "animate-spin" : ""}`}
              />
              {syncing
                ? "Đang gửi..."
                : isJobRunning
                  ? "Đang đồng bộ..."
                  : isCooldownActive
                    ? `Chờ ${cooldownSec}s`
                    : "Đồng bộ trận mới"}
            </button>

            <span className="mt-1.5 text-[11px] text-[#8A94A6]">
              {isCooldownActive
                ? `Cooldown 120s đang hoạt động (còn ${cooldownSec}s)`
                : "Sẵn sàng đồng bộ trận mới"}
            </span>
          </div>
        </div>
      </div>

      {/* Sync Job Feedback */}
      {(activeJob || syncMessage) && (
        <div
          className={`mt-4 flex flex-wrap items-center justify-between gap-2 rounded-md border px-4 py-2.5 text-xs ${
            activeJob?.status === "failed"
              ? "border-[#F43F5E]/40 bg-[#F43F5E]/10 text-[#FDA4AF]"
              : activeJob?.status === "finished"
                ? "border-[#2EE5A5]/40 bg-[#2EE5A5]/10 text-[#A7F3D0]"
                : "border-[#2D353F] bg-[#171C21] text-[#D8DEE9]"
          }`}
        >
          <div className="flex items-center gap-2">
            {activeJob?.status === "failed" ? (
              <AlertTriangle className="h-4 w-4 shrink-0" />
            ) : activeJob?.status === "finished" ? (
              <CheckCircle2 className="h-4 w-4 shrink-0" />
            ) : (
              <RefreshCw className="h-4 w-4 shrink-0 animate-spin" />
            )}
            <span>
              {syncMessage ||
                (activeJob
                  ? `Trạng thái đồng bộ (${activeJob.jobId.slice(0, 8)}): ${activeJob.status}`
                  : "")}
            </span>
          </div>
          {activeJob && (
            <span className="font-mono text-[11px] uppercase opacity-80">
              {activeJob.status}
            </span>
          )}
        </div>
      )}
    </section>
  );
}
