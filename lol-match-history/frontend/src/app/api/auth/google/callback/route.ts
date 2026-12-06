import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const COOKIE_TOKEN = "rift_oauth_token";
const COOKIE_USER = "rift_oauth_user";

function getBackendBaseUrl(): string {
  const raw = process.env.BACKEND_API_URL?.trim() || "http://127.0.0.1:5000";
  return raw.replace(/\/+$/, "");
}

export async function GET(req: NextRequest): Promise<NextResponse> {
  const ticket = req.nextUrl.searchParams.get("ticket")?.trim();
  const redirectHome = new URL("/", req.nextUrl.origin);

  if (!ticket) {
    redirectHome.searchParams.set("authError", "missing_ticket");
    return NextResponse.redirect(redirectHome, 302);
  }

  try {
    const upstream = await fetch(
      `${getBackendBaseUrl()}/api/v1/oauth/google/exchange`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify({ ticket }),
        cache: "no-store",
      },
    );

    if (!upstream.ok) {
      redirectHome.searchParams.set("authError", "ticket_exchange_failed");
      return NextResponse.redirect(redirectHome, 302);
    }

    const payload = (await upstream.json()) as {
      access_token?: string;
      expires_in?: number;
      user?: {
        sub?: string | null;
        name?: string | null;
        email?: string | null;
        picture?: string | null;
      };
    };

    if (!payload.access_token) {
      redirectHome.searchParams.set("authError", "invalid_token");
      return NextResponse.redirect(redirectHome, 302);
    }

    const maxAge =
      typeof payload.expires_in === "number" && payload.expires_in > 0
        ? payload.expires_in
        : 3600;

    const cookieOpts = {
      httpOnly: true,
      sameSite: "lax" as const,
      path: "/",
      maxAge,
      secure: process.env.NODE_ENV === "production",
    };

    const res = NextResponse.redirect(redirectHome, 302);
    res.headers.set("Cache-Control", "no-store");
    res.cookies.set(COOKIE_TOKEN, payload.access_token, cookieOpts);
    if (payload.user) {
      res.cookies.set(
        COOKIE_USER,
        JSON.stringify({
          name: payload.user.name ?? null,
          email: payload.user.email ?? null,
          picture: payload.user.picture ?? null,
        }),
        cookieOpts,
      );
    }
    return res;
  } catch {
    redirectHome.searchParams.set("authError", "backend_unreachable");
    return NextResponse.redirect(redirectHome, 302);
  }
}
