import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const COOKIE_TOKEN = "rift_oauth_token";
const COOKIE_USER = "rift_oauth_user";

interface StoredUser {
  name?: string | null;
  email?: string | null;
  picture?: string | null;
}

export async function GET(req: NextRequest): Promise<NextResponse> {
  const hasToken = Boolean(req.cookies.get(COOKIE_TOKEN)?.value);

  let user: StoredUser | null = null;
  const rawUser = req.cookies.get(COOKIE_USER)?.value;
  if (rawUser) {
    try {
      user = JSON.parse(rawUser) as StoredUser;
    } catch {
      user = null;
    }
  }

  return NextResponse.json(
    { hasToken, user },
    { status: 200, headers: { "Cache-Control": "no-store" } },
  );
}

export async function DELETE(): Promise<NextResponse> {
  const res = NextResponse.json(
    { hasToken: false, user: null },
    { status: 200, headers: { "Cache-Control": "no-store" } },
  );
  res.cookies.delete(COOKIE_TOKEN);
  res.cookies.delete(COOKIE_USER);
  return res;
}
