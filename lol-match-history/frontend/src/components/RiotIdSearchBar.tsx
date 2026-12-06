"use client";

import { useState, type FormEvent } from "react";
import { Globe, Search } from "lucide-react";

import { RIOT_REGIONS } from "@/lib/lol-constants";

interface RiotIdSearchBarProps {
  initialRegion: string;
  initialRiotId: string;
  loading: boolean;
  onSearch: (region: string, gameName: string, tagLine: string) => void;
}

export function RiotIdSearchBar({
  initialRegion,
  initialRiotId,
  loading,
  onSearch,
}: RiotIdSearchBarProps) {
  const [region, setRegion] = useState(initialRegion || "vn2");
  const [riotIdInput, setRiotIdInput] = useState(initialRiotId);
  const [validationError, setValidationError] = useState<string | null>(null);

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const raw = riotIdInput.trim();
    const hashIdx = raw.lastIndexOf("#");
    if (hashIdx <= 0 || hashIdx === raw.length - 1) {
      setValidationError(
        "Nhập Riot ID theo định dạng GameName#TagLine (ví dụ: YourName#VN2).",
      );
      return;
    }

    const gameName = raw.slice(0, hashIdx).trim();
    const tagLine = raw.slice(hashIdx + 1).trim();
    if (!gameName || gameName.length > 16 || !tagLine || tagLine.length > 4) {
      setValidationError("GameName tối đa 16 ký tự và TagLine tối đa 4 ký tự.");
      return;
    }

    setValidationError(null);
    onSearch(region, gameName, tagLine);
  }

  return (
    <section className="rounded-lg border border-[#232A31] bg-[#111519] p-5 sm:p-6">
      <div className="mb-4">
        <h1 className="text-xl font-bold tracking-tight text-[#ECEFF4] sm:text-2xl">
          Tra cứu Hồ sơ & Lịch sử đấu
        </h1>
        <p className="mt-1 text-sm text-[#9BA5B4]">
          Tìm kiếm theo khu vực và Riot ID (<code className="text-[#E2C078]">GameName#TagLine</code>) để xem thứ hạng, đồng bộ trận mới và phân tích hậu trận.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="flex flex-col gap-2.5 sm:flex-row">
        <div className="relative sm:w-52">
          <Globe className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-[#687385]" />
          <select
            aria-label="Khu vực Riot"
            value={region}
            onChange={(e) => setRegion(e.target.value)}
            disabled={loading}
            className="h-10 w-full appearance-none rounded-md border border-[#262D35] bg-[#0B0E11] pr-8 pl-9 text-sm font-medium text-[#ECEFF4] outline-none transition focus:border-[#E2C078] disabled:opacity-60"
          >
            {RIOT_REGIONS.map((r) => (
              <option key={r.value} value={r.value} className="bg-[#111519] text-[#ECEFF4]">
                {r.label}
              </option>
            ))}
          </select>
        </div>

        <div className="relative flex-1">
          <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-[#687385]" />
          <input
            type="text"
            aria-label="Riot ID"
            placeholder="GameName#TagLine"
            value={riotIdInput}
            onChange={(e) => setRiotIdInput(e.target.value)}
            disabled={loading}
            className="h-10 w-full rounded-md border border-[#262D35] bg-[#0B0E11] pr-4 pl-9 text-sm text-[#ECEFF4] placeholder:text-[#556070] outline-none transition focus:border-[#E2C078] disabled:opacity-60"
          />
        </div>

        <button
          type="submit"
          disabled={loading}
          className="inline-flex h-10 items-center justify-center gap-2 rounded-md bg-[#E2C078] px-5 text-sm font-semibold text-[#0B0E11] transition hover:bg-[#ebd093] disabled:cursor-not-allowed disabled:opacity-60"
        >
          {loading ? "Đang tra cứu..." : "Tra cứu"}
        </button>
      </form>

      {validationError && (
        <p className="mt-2.5 text-xs font-medium text-[#F43F5E]" role="alert">
          {validationError}
        </p>
      )}
    </section>
  );
}
