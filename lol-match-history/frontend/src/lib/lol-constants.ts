export interface RegionOption {
  value: string;
  label: string;
  group: string;
}

export const RIOT_REGIONS: RegionOption[] = [
  { value: "vn2", label: "VN2 — Việt Nam", group: "SEA" },
  { value: "kr", label: "KR — Korea", group: "Asia" },
  { value: "sg2", label: "SG2 — Singapore", group: "SEA" },
  { value: "tw2", label: "TW2 — Taiwan", group: "SEA" },
  { value: "jp1", label: "JP1 — Japan", group: "Asia" },
  { value: "oc1", label: "OC1 — Oceania", group: "SEA" },
  { value: "na1", label: "NA1 — North America", group: "Americas" },
  { value: "euw1", label: "EUW1 — Europe West", group: "Europe" },
  { value: "eun1", label: "EUN1 — Europe Nordic & East", group: "Europe" },
  { value: "br1", label: "BR1 — Brazil", group: "Americas" },
  { value: "la1", label: "LA1 — LAN", group: "Americas" },
  { value: "la2", label: "LA2 — LAS", group: "Americas" },
  { value: "tr1", label: "TR1 — Turkey", group: "Europe" },
  { value: "ru", label: "RU — Russia", group: "Europe" },
];

export interface QueueOption {
  id: number;
  label: string;
  shortLabel: string;
}

export const QUEUE_OPTIONS: QueueOption[] = [
  { id: 420, label: "Xếp hạng Đơn/Đôi (420)", shortLabel: "Ranked Solo" },
  { id: 440, label: "Xếp hạng Linh hoạt (440)", shortLabel: "Ranked Flex" },
  { id: 400, label: "Thường Cấm Chọn (400)", shortLabel: "Normal Draft" },
  { id: 490, label: "Đấu Nhanh (490)", shortLabel: "Quickplay" },
  { id: 450, label: "ARAM (450)", shortLabel: "ARAM" },
  { id: 1700, label: "Võ Đài (1700)", shortLabel: "Arena" },
];

export function getQueueLabel(queueId: number): string {
  const match = QUEUE_OPTIONS.find((q) => q.id === queueId);
  return match ? match.shortLabel : `Queue #${queueId}`;
}

export const ROLE_LABELS: Record<string, string> = {
  TOP: "Đường Trên",
  JUNGLE: "Đi Rừng",
  MIDDLE: "Đường Giữa",
  BOTTOM: "Xạ Thủ",
  UTILITY: "Hỗ Trợ",
};

export function formatRole(position: string | null | undefined): string {
  if (!position) return "Tự do";
  return ROLE_LABELS[position.toUpperCase()] ?? position;
}

export function formatDuration(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${mins}:${secs.toString().padStart(2, "0")}`;
}

export function formatRelativeTime(epochMs: number): string {
  const diffSec = Math.max(0, Math.floor((Date.now() - epochMs) / 1000));
  if (diffSec < 60) return "Vừa xong";
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return `${mins} phút trước`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours} giờ trước`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days} ngày trước`;
  return new Date(epochMs).toLocaleDateString("vi-VN");
}

export function formatIsoDateTime(iso: string | null): string {
  if (!iso) return "Chưa đồng bộ";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("vi-VN", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}

export function getProfileIconUrl(patch: string, iconId: number | null): string {
  const resolvedPatch = patch && /^\d+\.\d+\.\d+$/.test(patch) ? patch : "15.10.1";
  const id = iconId ?? 29;
  return `https://ddragon.leagueoflegends.com/cdn/${resolvedPatch}/img/profileicon/${id}.png`;
}

export function formatRank(tier: string | null, rank: string | null): string {
  if (!tier) return "Chưa xếp hạng";
  const upper = tier.toUpperCase();
  if (upper === "MASTER" || upper === "GRANDMASTER" || upper === "CHALLENGER") {
    return upper;
  }
  return rank ? `${upper} ${rank}` : upper;
}

export function getTierAccentClass(tier: string | null): string {
  switch ((tier || "").toUpperCase()) {
    case "CHALLENGER":
      return "text-amber-300 border-amber-400/40 bg-amber-500/10";
    case "GRANDMASTER":
      return "text-rose-300 border-rose-400/40 bg-rose-500/10";
    case "MASTER":
      return "text-purple-300 border-purple-400/40 bg-purple-500/10";
    case "DIAMOND":
      return "text-sky-300 border-sky-400/40 bg-sky-500/10";
    case "EMERALD":
      return "text-emerald-300 border-emerald-400/40 bg-emerald-500/10";
    case "PLATINUM":
      return "text-teal-300 border-teal-400/40 bg-teal-500/10";
    case "GOLD":
      return "text-yellow-300 border-yellow-400/40 bg-yellow-500/10";
    case "SILVER":
      return "text-slate-200 border-slate-400/40 bg-slate-500/10";
    case "BRONZE":
      return "text-orange-300 border-orange-400/40 bg-orange-500/10";
    default:
      return "text-slate-300 border-slate-600/50 bg-slate-800/60";
  }
}
