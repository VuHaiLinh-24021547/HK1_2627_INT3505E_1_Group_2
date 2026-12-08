"use client";

import { useEffect, useState } from "react";
import { LogIn, LogOut } from "lucide-react";

interface AuthSessionState {
  hasToken: boolean;
  user: {
    name?: string | null;
    email?: string | null;
    picture?: string | null;
  } | null;
}

export function AuthModeSelector() {
  const [session, setSession] = useState<AuthSessionState>({
    hasToken: false,
    user: null,
  });
  const [loading, setLoading] = useState(true);
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/auth/session", { cache: "no-store" })
      .then((res) => (res.ok ? (res.json() as Promise<AuthSessionState>) : null))
      .then((data) => {
        if (!cancelled && data) setSession(data);
      })
      .catch(() => {
        // Ignore initial session check failure
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function handleSignOut() {
    setSigningOut(true);
    try {
      const res = await fetch("/api/auth/session", { method: "DELETE" });
      if (res.ok) {
        setSession({ hasToken: false, user: null });
      }
    } finally {
      setSigningOut(false);
    }
  }

  if (loading) {
    return (
      <div className="h-9 w-36 rounded-md border border-[#232A31] bg-[#151A20]" />
    );
  }

  if (!session.hasToken) {
    return (
      <a
        href="/api/auth/google/login"
        className="inline-flex h-9 items-center gap-2 rounded-md bg-[#ECEFF4] px-3.5 text-xs font-semibold text-[#0B0E11] transition hover:bg-white"
      >
        <LogIn className="h-3.5 w-3.5" />
        Đăng nhập Google
      </a>
    );
  }

  const displayName = session.user?.name || session.user?.email || "Google User";

  return (
    <div className="flex items-center gap-2">
      <div className="inline-flex h-9 items-center gap-2 rounded-md border border-[#262D35] bg-[#151A20] px-2.5 text-xs text-[#ECEFF4]">
        {session.user?.picture ? (
          <img
            src={session.user.picture}
            alt={displayName}
            width={20}
            height={20}
            referrerPolicy="no-referrer"
            className="h-5 w-5 rounded-full object-cover"
          />
        ) : null}
        <span className="max-w-[160px] truncate font-medium">{displayName}</span>
      </div>

      <button
        type="button"
        disabled={signingOut}
        onClick={() => void handleSignOut()}
        aria-label="Đăng xuất Google"
        className="inline-flex h-9 items-center gap-1.5 rounded-md border border-[#262D35] bg-[#151A20] px-2.5 text-xs font-medium text-[#9BA5B4] transition hover:border-[#F43F5E]/60 hover:text-[#F43F5E] disabled:opacity-50"
      >
        <LogOut className="h-3.5 w-3.5" />
        <span className="hidden sm:inline">Đăng xuất</span>
      </button>
    </div>
  );
}
