import crypto from "node:crypto";
import { NextRequest, NextResponse } from "next/server";
import { clearServerClientToken, getServerClientToken } from "@/lib/server/bff-auth";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

function getBackendBaseUrl(): string {
  const raw = process.env.BACKEND_API_URL?.trim() || "http://127.0.0.1:5000";
  return raw.replace(/\/+$/, "");
}

const UPSTREAM_TIMEOUT_MS = 20_000;
const MAX_BODY_BYTES = 1024 * 1024; // 1 MiB

type HttpMethod = "GET" | "POST";

interface AllowedRoute {
  method: HttpMethod;
  pattern: RegExp;
  requiresAuth: boolean;
}

const ALLOWED_ROUTES: AllowedRoute[] = [
  { method: "GET", pattern: /^health$/, requiresAuth: false },
  {
    method: "GET",
    pattern: /^regions\/[^/]+\/players\/[^/]+\/[^/]+$/,
    requiresAuth: true,
  },
  {
    method: "GET",
    pattern: /^players\/[^/]+\/matches$/,
    requiresAuth: true,
  },
  {
    method: "POST",
    pattern: /^players\/[^/]+\/sync-jobs$/,
    requiresAuth: true,
  },
  {
    method: "GET",
    pattern: /^sync-jobs\/[^/]+$/,
    requiresAuth: true,
  },
  {
    method: "GET",
    pattern: /^matches\/[^/]+\/review$/,
    requiresAuth: true,
  },
  {
    method: "GET",
    pattern: /^static-catalogs$/,
    requiresAuth: true,
  },
  {
    method: "GET",
    pattern: /^static-catalogs\/[^/]+$/,
    requiresAuth: true,
  },
];

const FORWARDED_RESPONSE_HEADERS = [
  "content-type",
  "x-trace-id",
  "retry-after",
  "idempotent-replayed",
  "etag",
  "cache-control",
  "vary",
];

function buildCorsHeaders(req: NextRequest): Headers {
  const headers = new Headers();
  const origin = req.headers.get("origin");
  const allowedEnv = (process.env.BFF_ALLOWED_ORIGINS || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

  if (origin) {
    const sameOrigin = origin === req.nextUrl.origin;
    if (sameOrigin || allowedEnv.includes(origin) || allowedEnv.includes("*")) {
      headers.set("Access-Control-Allow-Origin", origin);
      headers.set("Vary", "Origin");
    }
  }

  headers.set("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
  headers.set(
    "Access-Control-Allow-Headers",
    "Content-Type, Accept, Idempotency-Key, If-None-Match",
  );
  headers.set("Access-Control-Max-Age", "600");
  return headers;
}

function problemResponse(
  req: NextRequest,
  status: number,
  code: string,
  title: string,
  detail: string,
): NextResponse {
  const traceId = crypto.randomBytes(16).toString("hex");
  const headers = buildCorsHeaders(req);
  headers.set("Content-Type", "application/problem+json; charset=utf-8");
  headers.set("X-Trace-Id", traceId);
  headers.set("Cache-Control", "no-store");

  return new NextResponse(
    JSON.stringify({
      type: `https://lol-match-history.local/errors/${code.toLowerCase().replace(/_/g, "-")}`,
      title,
      status,
      detail,
      instance: req.nextUrl.pathname,
      traceId,
      code,
    }),
    { status, headers },
  );
}

function sanitizeSegments(rawSegments: string[]): string[] | null {
  if (!rawSegments.length) return null;
  for (const seg of rawSegments) {
    if (!seg || seg === "." || seg === ".." || seg.includes("\\") || seg.includes("\0")) {
      return null;
    }
  }
  return rawSegments;
}

function matchAllowedRoute(method: HttpMethod, joinedPath: string): AllowedRoute | null {
  for (const route of ALLOWED_ROUTES) {
    if (route.method === method && route.pattern.test(joinedPath)) {
      return route;
    }
  }
  return null;
}

async function forwardToBackend(
  req: NextRequest,
  method: HttpMethod,
  encodedPath: string,
  bodyBuffer: ArrayBuffer | undefined,
  requiresAuth: boolean,
  userBearerToken?: string,
): Promise<Response> {
  const upstreamHeaders = new Headers();
  upstreamHeaders.set("Accept", req.headers.get("accept") || "application/json");

  const contentType = req.headers.get("content-type");
  if (method === "POST" && contentType) {
    upstreamHeaders.set("Content-Type", contentType);
  }

  const idemKey = req.headers.get("idempotency-key");
  if (idemKey) {
    upstreamHeaders.set("Idempotency-Key", idemKey);
  }

  const ifNoneMatch = req.headers.get("if-none-match");
  if (ifNoneMatch) {
    upstreamHeaders.set("If-None-Match", ifNoneMatch);
  }

  if (requiresAuth && userBearerToken) {
    upstreamHeaders.set("Authorization", `Bearer ${userBearerToken}`);
  }

  const upstreamUrl = `${getBackendBaseUrl()}/api/v1/${encodedPath}${req.nextUrl.search}`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), UPSTREAM_TIMEOUT_MS);

  try {
    return await fetch(upstreamUrl, {
      method,
      headers: upstreamHeaders,
      body: method === "POST" && bodyBuffer && bodyBuffer.byteLength > 0 ? bodyBuffer : undefined,
      cache: "no-store",
      signal: controller.signal,
    });
  } finally {
    clearTimeout(timer);
  }
}

async function handleProxy(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> },
  method: HttpMethod,
): Promise<NextResponse> {
  const { path: rawSegments } = await context.params;
  const segments = sanitizeSegments(rawSegments);
  if (!segments) {
    return problemResponse(
      req,
      400,
      "INVALID_PROXY_PATH",
      "Bad Request",
      "Requested API path contains invalid segments.",
    );
  }

  const normalizedPath = segments.join("/");
  if (segments[0]?.toLowerCase() === "oauth") {
    return problemResponse(
      req,
      403,
      "OAUTH_PROXY_FORBIDDEN",
      "Forbidden",
      "Direct access to backend OAuth endpoints through the BFF proxy is forbidden.",
    );
  }

  const matched = matchAllowedRoute(method, normalizedPath);
  if (!matched) {
    return problemResponse(
      req,
      404,
      "BFF_ROUTE_NOT_FOUND",
      "Not Found",
      `Endpoint '${method} /api/lol/${normalizedPath}' is not exposed by the BFF proxy.`,
    );
  }

  const encodedPath = segments.map((s) => encodeURIComponent(s)).join("/");
  let bodyBuffer: ArrayBuffer | undefined;
  if (method === "POST") {
    const contentLengthHeader = req.headers.get("content-length");
    const declaredLength = contentLengthHeader ? Number(contentLengthHeader) : NaN;
    if (Number.isFinite(declaredLength) && declaredLength > MAX_BODY_BYTES) {
      return problemResponse(
        req,
        413,
        "PAYLOAD_TOO_LARGE",
        "Payload Too Large",
        `Request body exceeds the maximum allowed size of ${MAX_BODY_BYTES} bytes.`,
      );
    }
    bodyBuffer = await req.arrayBuffer();
    if (bodyBuffer.byteLength > MAX_BODY_BYTES) {
      return problemResponse(
        req,
        413,
        "PAYLOAD_TOO_LARGE",
        "Payload Too Large",
        `Request body exceeds the maximum allowed size of ${MAX_BODY_BYTES} bytes.`,
      );
    }
  }

  const googleToken = req.cookies.get("rift_oauth_token")?.value?.trim();
  let bearerToken: string | undefined = googleToken;
  let usingFallbackClientToken = false;

  if (matched.requiresAuth && !bearerToken) {
    const serverToken = await getServerClientToken();
    if (serverToken) {
      bearerToken = serverToken;
      usingFallbackClientToken = true;
    }
  }

  if (matched.requiresAuth && !bearerToken) {
    return problemResponse(
      req,
      401,
      "GOOGLE_OAUTH_REQUIRED",
      "Unauthorized",
      "Chưa đăng nhập Google OAuth. Hãy nhấn Đăng nhập Google ở thanh tiêu đề hoặc dán token từ callback.",
    );
  }

  let upstream: Response;
  try {
    upstream = await forwardToBackend(
      req,
      method,
      encodedPath,
      bodyBuffer,
      matched.requiresAuth,
      bearerToken,
    );
    if (upstream.status === 401 && usingFallbackClientToken) {
      clearServerClientToken();
      const refreshed = await getServerClientToken(true);
      if (refreshed) {
        upstream = await forwardToBackend(
          req,
          method,
          encodedPath,
          bodyBuffer,
          matched.requiresAuth,
          refreshed,
        );
      }
    }
  } catch {
    return problemResponse(
      req,
      502,
      "BACKEND_UNREACHABLE",
      "Bad Gateway",
      "Could not connect to the Flask API backend. Ensure the backend server is running.",
    );
  }

  const responseHeaders = buildCorsHeaders(req);
  for (const headerName of FORWARDED_RESPONSE_HEADERS) {
    const val = upstream.headers.get(headerName);
    if (val) {
      responseHeaders.set(headerName, val);
    }
  }

  const upstreamLocation = upstream.headers.get("location");
  if (upstreamLocation) {
    responseHeaders.set(
      "Location",
      upstreamLocation.replace(/^\/api\/v1\//, "/api/lol/"),
    );
  }

  if (upstream.status === 304 || upstream.status === 204) {
    return new NextResponse(null, {
      status: upstream.status,
      headers: responseHeaders,
    });
  }

  const payload = await upstream.arrayBuffer();
  return new NextResponse(payload, {
    status: upstream.status,
    headers: responseHeaders,
  });
}

export async function OPTIONS(req: NextRequest): Promise<NextResponse> {
  return new NextResponse(null, {
    status: 204,
    headers: buildCorsHeaders(req),
  });
}

export async function GET(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<NextResponse> {
  return handleProxy(req, context, "GET");
}

export async function POST(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<NextResponse> {
  return handleProxy(req, context, "POST");
}

function methodNotAllowed(req: NextRequest): NextResponse {
  const res = problemResponse(
    req,
    405,
    "METHOD_NOT_ALLOWED",
    "Method Not Allowed",
    `HTTP method '${req.method}' is not allowed on '${req.nextUrl.pathname}'.`,
  );
  res.headers.set("Allow", "GET, POST, OPTIONS");
  return res;
}

export async function PUT(req: NextRequest): Promise<NextResponse> {
  return methodNotAllowed(req);
}

export async function PATCH(req: NextRequest): Promise<NextResponse> {
  return methodNotAllowed(req);
}

export async function DELETE(req: NextRequest): Promise<NextResponse> {
  return methodNotAllowed(req);
}
