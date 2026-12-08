import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

function getBackendBaseUrl(): string {
  const raw = process.env.BACKEND_API_URL?.trim() || "http://127.0.0.1:5000";
  return raw.replace(/\/+$/, "");
}

export async function GET(req: NextRequest): Promise<NextResponse> {
  const callbackUrl = `${req.nextUrl.origin}/api/auth/google/callback`;
  const qs = new URLSearchParams({
    mode: "json",
    next: callbackUrl,
  });

  try {
    const upstream = await fetch(
      `${getBackendBaseUrl()}/api/v1/oauth/google/login?${qs.toString()}`,
      { cache: "no-store" },
    );

    if (!upstream.ok) {
      const errUrl = new URL("/", req.nextUrl.origin);
      errUrl.searchParams.set("authError", "google_oauth_unavailable");
      return NextResponse.redirect(errUrl, 302);
    }

    const data = (await upstream.json()) as { authorizationUrl?: string };
    if (!data.authorizationUrl) {
      const errUrl = new URL("/", req.nextUrl.origin);
      errUrl.searchParams.set("authError", "missing_auth_url");
      return NextResponse.redirect(errUrl, 302);
    }

    return NextResponse.redirect(data.authorizationUrl, 302);
  } catch {
    const errUrl = new URL("/", req.nextUrl.origin);
    errUrl.searchParams.set("authError", "backend_unreachable");
    return NextResponse.redirect(errUrl, 302);
  }
}
