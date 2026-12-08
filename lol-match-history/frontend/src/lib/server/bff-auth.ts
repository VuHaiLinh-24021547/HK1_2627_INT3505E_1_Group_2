interface CachedToken {
  accessToken: string;
  expiresAtMs: number;
}

let cachedToken: CachedToken | null = null;
let inflightPromise: Promise<string | null> | null = null;

function getBackendBaseUrl(): string {
  const raw = process.env.BACKEND_API_URL?.trim() || "http://127.0.0.1:5000";
  return raw.replace(/\/+$/, "");
}

export function clearServerClientToken(): void {
  cachedToken = null;
}

export async function getServerClientToken(forceRefresh = false): Promise<string | null> {
  const clientId = process.env.BACKEND_CLIENT_ID?.trim();
  const clientSecret = process.env.BACKEND_CLIENT_SECRET?.trim();
  if (!clientId || !clientSecret) {
    return null;
  }

  const now = Date.now();
  if (!forceRefresh && cachedToken && cachedToken.expiresAtMs - 15_000 > now) {
    return cachedToken.accessToken;
  }

  if (!forceRefresh && inflightPromise) {
    return inflightPromise;
  }

  const fetchPromise = (async (): Promise<string | null> => {
    try {
      const payload: Record<string, string> = {
        grant_type: "client_credentials",
        client_id: clientId,
        client_secret: clientSecret,
      };
      const configuredScope = process.env.BACKEND_OAUTH_SCOPES?.trim();
      if (configuredScope) {
        payload.scope = configuredScope;
      }
      const res = await fetch(`${getBackendBaseUrl()}/api/v1/oauth/tokens`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify(payload),
        cache: "no-store",
      });
      if (!res.ok) {
        return null;
      }
      const data = (await res.json()) as { access_token?: string; expires_in?: number };
      if (!data.access_token) {
        return null;
      }
      const ttlMs = Math.max(60, Number(data.expires_in || 3600)) * 1000;
      cachedToken = {
        accessToken: data.access_token,
        expiresAtMs: Date.now() + ttlMs,
      };
      return data.access_token;
    } catch {
      return null;
    } finally {
      inflightPromise = null;
    }
  })();

  inflightPromise = fetchPromise;
  return fetchPromise;
}

