# RiftReview API Documentation (`/api/v1`)

Tài liệu API chính thức cho **RiftReview — LoL Match History & Analytics API**.

---

## 1. OpenAPI Specification & Interactive Docs

- **Hợp đồng OpenAPI 3.0.3:** [`docs/openapi.yaml`](./openapi.yaml)
- **Swagger UI (Interactive):** `http://127.0.0.1:5000/api/v1/docs/` *(hoặc `http://127.0.0.1:5000/docs`)*
- **Raw OpenAPI YAML Endpoint:** `GET http://127.0.0.1:5000/api/v1/openapi.yaml`
- **Postman Collection v2.1 (20 mục, gồm cả Error Paths):** [`postman/riftreview_api_v1.postman_collection.json`](../postman/riftreview_api_v1.postman_collection.json)
- **Kiểm chứng tự động:** `pytest tests/unit/test_openapi_spec.py -v` (validate chuẩn OAS 3.0.3, kiểm tra 100% route `/api/v1/*` và đối chiếu response JSON với schema).

---

## 2. Quickstart Guide (Sử dụng API trong 3 bước)

Giả sử dịch vụ RiftReview API đã chạy tại `BASE_URL` (ví dụ `http://127.0.0.1:5000/api/v1` hoặc `https://api.riftreview.dev/api/v1`), bạn có thể tích hợp và gọi API chỉ với 3 bước:

### Bước 1: Lấy Access Token (`POST /oauth/tokens`)
```bash
export BASE_URL="http://127.0.0.1:5000/api/v1"
TOKEN=$(curl -s -X POST "$BASE_URL/oauth/tokens" \
  -H "Content-Type: application/json" \
  -d '{"grant_type":"client_credentials","client_id":"demo-client","client_secret":"<your-secret>"}' \
  | python3 -c "import sys, json; print(json.load(sys.stdin)['access_token'])")
```

### Bước 2: Tra cứu Player & Lấy PUUID (`GET /regions/{region}/players/{gameName}/{tagLine}`)
```bash
PUUID=$(curl -s "$BASE_URL/regions/vn2/players/Player1/VN2" \
  -H "Authorization: Bearer $TOKEN" \
  | python3 -c "import sys, json; print(json.load(sys.stdin)['puuid'])")
```

### Bước 3: Lấy Lịch sử đấu & Phân tích Hậu trận (`GET /players/{puuid}/matches` → `GET /matches/{matchId}/review`)
```bash
# Lấy trận gần nhất
MATCH_ID=$(curl -s "$BASE_URL/players/$PUUID/matches?limit=1" \
  -H "Authorization: Bearer $TOKEN" \
  | python3 -c "import sys, json; print(json.load(sys.stdin)['data'][0]['matchId'])")

# Xem chi tiết hậu trận (Bảng điểm + Timeline + Win Probability / WPA%)
curl -s "$BASE_URL/matches/$MATCH_ID/review?focusPuuid=$PUUID" \
  -H "Authorization: Bearer $TOKEN"
```

### Ví dụ dùng theo phong cách SDK (Python / TypeScript)
Nếu đóng gói thành SDK client (`RiftReviewClient`), luồng gọi API của consumer chỉ gói gọn trong vài dòng:

```python
# Ví dụ sử dụng RiftReview SDK (wrapper trên httpx/requests)
client = RiftReviewClient(
    base_url="https://api.riftreview.dev/api/v1",
    client_id="demo-client",
    client_secret="<your-secret>",
)

player = client.players.get_by_riot_id("vn2", "Player1", "VN2")
if player["canSync"]:
    job = client.sync_jobs.create(player["puuid"], region="vn2", count=10)
    client.sync_jobs.wait_until_done(job["jobId"])

history = client.players.list_matches(player["puuid"], limit=5)
review = client.matches.get_review(history["data"][0]["matchId"], focus_puuid=player["puuid"])
print(review["analytics"]["highlights"])
```

---

## 3. Thông tin Xác thực (Authentication & Authorization)

RiftReview API sử dụng **OAuth 2.0** kết hợp **JWT ký bất đối xứng (`RS256` / `ES256`)**. Mọi endpoint nghiệp vụ (ngoại trừ `/health`, `/docs`, `/openapi.yaml`, `/metrics`) đều yêu cầu xác thực.

### 3.1 Cách gửi Token trong mỗi Request
Gắn JWT vào HTTP Header theo chuẩn Bearer:
```text
Authorization: Bearer <access_token>
```
> **Lưu ý:** Tuyệt đối **không** truyền token qua query string (`?access_token=...` sẽ bị từ chối với `401 TOKEN_IN_QUERY_FORBIDDEN`).

---

### 3.2 Chọn luồng xác thực phù hợp cho Consumer

#### Luồng A: Server-to-Server / Backend / SDK (`client_credentials`)
Dùng cho backend service, BFF Proxy, Discord Bot hoặc môi trường Dev/Sandbox:
1. **Nhận thông tin xác thực:** Lấy cặp `client_id` và `client_secret` (kèm danh sách `scopes` được cấp) từ quản trị viên hệ thống / `.env` (`OAUTH_CLIENTS`) — **giữ bí mật ở server-side**, không nhúng vào code trình duyệt.
2. **Đổi lấy Access Token** (`POST /api/v1/oauth/tokens`, hỗ trợ gửi credentials qua JSON body hoặc `Authorization: Basic base64(client_id:client_secret)`):

```bash
curl -s -X POST "$BASE_URL/oauth/tokens" \
  -H "Content-Type: application/json" \
  -d '{
    "grant_type": "client_credentials",
    "client_id": "<your-client-id>",
    "client_secret": "<your-client-secret>",
    "scope": "players:read players:sync matches:read static:read"
  }'
```

**Response (`200 OK`, kèm `Cache-Control: no-store`):**
```json
{
  "access_token": "eyJhbGciOiJSUzI1NiIsImtpZCI6ImxvbC1tYXRjaC1oaXN0b3J5LWRldiIsInR5cCI6IkpXVCJ9...",
  "token_type": "Bearer",
  "expires_in": 900,
  "scope": "matches:read players:read players:sync static:read"
}
```
- **Thời hạn & Làm mới (Refresh):** Token có hạn **`900` giây (15 phút)**. API không dùng `refresh_token`; khi sắp hết hạn (ví dụ còn `< 30s`) hoặc nhận `401 TOKEN_EXPIRED`, client/SDK gọi lại `POST /oauth/tokens` để lấy token mới.

#### Luồng B: Đăng nhập Người dùng cuối ở Production (Google OAuth 2.0 / OIDC)
Dùng cho Web App / Mobile App có người dùng đăng nhập bằng tài khoản Google:
1. Chuyển hướng trình duyệt tới `GET /api/v1/oauth/google/login?next=https://your-app.com/auth/callback` *(origin của `next` phải nằm trong danh sách cho phép)*.
2. Người dùng đăng nhập Google → hệ thống kiểm tra `state`, `nonce` và chữ ký Google ID Token qua JWKS, rồi chuyển hướng về `https://your-app.com/auth/callback?ticket=<one-time-ticket>` (hoặc trả thẳng JSON nếu không truyền `next`).
3. Backend của bạn gọi `POST /api/v1/oauth/google/exchange` với `{"ticket": "<one-time-ticket>"}` (hiệu lực `60s`, dùng 1 lần) để nhận `access_token` (Google ID Token) và thông tin `user` (`sub`, `email`, `emailVerified`, `name`, `picture`).

---

### 3.3 Phân quyền (`Scopes`) & Thu hồi Token (`RFC 7009`)

| Scope | Endpoint được phép truy cập |
| :--- | :--- |
| `players:read` | `GET /api/v1/regions/{region}/players/{gameName}/{tagLine}` |
| `players:sync` | `POST /api/v1/players/{puuid}/sync-jobs`, `GET /api/v1/sync-jobs/{jobId}` *(chỉ `client_id`/`sub` tạo job mới xem được)* |
| `matches:read` | `GET /api/v1/players/{puuid}/matches`, `GET /api/v1/matches/{matchId}/review` |
| `static:read` | `GET /api/v1/static-catalogs`, `GET /api/v1/static-catalogs/{patch}` |

**Thu hồi token khi đăng xuất hoặc nghi ngờ lộ (`POST /api/v1/oauth/revocations`):**
```bash
curl -s -X POST "$BASE_URL/oauth/revocations" \
  -H "Content-Type: application/json" \
  -d '{"token": "<access_token>", "client_id": "<your-client-id>", "client_secret": "<your-client-secret>"}'
```

---

### 3.4 Các mã lỗi Xác thực & Phân quyền thường gặp

| HTTP | `code` (RFC 9457) | Nguyên nhân & Cách xử lý |
| :---: | :--- | :--- |
| `401` | `AUTHENTICATION_REQUIRED` | Thiếu header `Authorization: Bearer <token>` → Gắn token vào header. |
| `401` | `TOKEN_EXPIRED` | JWT đã hết hạn (`exp`) → Xin lại token mới. |
| `401` | `TOKEN_REVOKED` | JWT đã bị thu hồi qua `/oauth/revocations` → Xin lại token mới. |
| `401` | `INVALID_TOKEN` / `INVALID_CLIENT` | Token sai định dạng/chữ ký hoặc sai `client_id`/`client_secret`. |
| `401` | `TOKEN_IN_QUERY_FORBIDDEN` | Gửi `?access_token=...` trên URL → Chuyển sang header `Authorization`. |
| `403` | `INSUFFICIENT_SCOPE` | Token hợp lệ nhưng thiếu `scope` cho endpoint → Xin token có đủ `scope` (xem bảng 3.3). |

---

## 4. Examples — Request & Response các Endpoint chính

### 4.1 Health Check (`GET /api/v1/health`)
```bash
curl -s "http://127.0.0.1:5000/api/v1/health"
```
```json
{
  "status": "ok",
  "database": "up",
  "redis": "up",
  "syncMode": "thread",
  "version": "1.0.0",
  "timestamp": "2026-12-15T11:55:00Z"
}
```

### 4.2 Tra cứu Hồ sơ Người chơi (`GET /api/v1/regions/{region}/players/{gameName}/{tagLine}`)
```bash
curl -s "http://127.0.0.1:5000/api/v1/regions/vn2/players/Player1/VN2" \
  -H "Authorization: Bearer $TOKEN"
```
```json
{
  "puuid": "demo-puuid-player1-vn2-00000000000000000000000000000000000000000001",
  "region": "vn2",
  "gameName": "Player1",
  "tagLine": "VN2",
  "riotId": "Player1#VN2",
  "profileIconId": 588,
  "summonerLevel": 240,
  "rank": { "tier": "EMERALD", "division": "II", "lp": 64, "wins": 42, "losses": 38 },
  "canSync": true,
  "cooldownRemainingSec": 0
}
```

### 4.3 Đồng bộ Bất đồng bộ & Idempotency (`POST /api/v1/players/{puuid}/sync-jobs`)
```bash
curl -i -X POST "http://127.0.0.1:5000/api/v1/players/$PUUID/sync-jobs" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: 550e8400-e29b-41d4-a716-446655440000" \
  -d '{"region": "vn2", "count": 5}'
```
Response `202 Accepted` (kèm header `Location: /api/v1/sync-jobs/<jobId>`):
```json
{
  "jobId": "8f2a9d4c1b7e40a1b5f2a3c4d5e6f708",
  "status": "queued",
  "puuid": "demo-puuid-player1-vn2-00000000000000000000000000000000000000000001",
  "region": "vn2",
  "count": 5,
  "queueId": null,
  "createdAt": "2026-12-15T11:56:00Z"
}
```
Kiểm tra trạng thái job:
```bash
curl -s "http://127.0.0.1:5000/api/v1/sync-jobs/$JOB_ID" \
  -H "Authorization: Bearer $TOKEN"
```

### 4.4 Lịch sử đấu Cursor Pagination (`GET /api/v1/players/{puuid}/matches`)
```bash
curl -s "http://127.0.0.1:5000/api/v1/players/$PUUID/matches?limit=5&queueId=420" \
  -H "Authorization: Bearer $TOKEN"
```
```json
{
  "data": [
    {
      "matchId": "VN2_492817269",
      "queueId": 420,
      "gameCreation": 1763732400000,
      "gameDuration": 2475,
      "patch": "16.23",
      "player": {
        "championId": 157,
        "win": true,
        "kills": 9,
        "deaths": 3,
        "assists": 7,
        "kda": 5.33,
        "csTotal": 258,
        "csPerMin": 6.25
      },
      "participants": [ "..." ]
    }
  ],
  "summary": {
    "games": 8,
    "wins": 5,
    "losses": 3,
    "winRate": 62.5,
    "avgKda": 3.85,
    "avgCsPerMin": 6.9
  },
  "pagination": {
    "limit": 5,
    "nextCursor": "MTc2MzcyMTYwMDAwMHxWTjJfNDkyODE3MjY1...",
    "hasMore": true
  }
}
```

### 4.5 Phân tích Hậu trận (`GET /api/v1/matches/{matchId}/review`)
```bash
curl -s "http://127.0.0.1:5000/api/v1/matches/VN2_492817269/review?focusPuuid=$PUUID" \
  -H "Authorization: Bearer $TOKEN"
```
Trả về `teams` (2 đội), `participants` (10 người kèm `itemPurchases`), `timeline` (`frames`, `participantFrames`, `keyEvents`, `killEvents`) và `analytics` (`modelSource`, `initialBlueWinRate`, `laneMatchups`, `winProbabilityFrames`, `eventTimeline`, `highlights`, `playerContributions`).

### 4.6 Static Catalogs & Conditional Caching (`GET /api/v1/static-catalogs/latest`)
```bash
# Lần 1: nhận 200 OK kèm header ETag: "16.23.1:vi_VN:..."
curl -i "http://127.0.0.1:5000/api/v1/static-catalogs/latest?lang=vi_VN" \
  -H "Authorization: Bearer $TOKEN"

# Lần 2: gửi kèm If-None-Match -> nhận 304 Not Modified (tiết kiệm băng thông)
curl -i "http://127.0.0.1:5000/api/v1/static-catalogs/latest?lang=vi_VN" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'If-None-Match: "<etag-from-previous-response>"'
```

### 4.7 Chuẩn Lỗi RFC 9457 (`application/problem+json`)
Mọi lỗi `4xx`/`5xx` đều trả kèm header `X-Trace-Id` và body chuẩn:
```json
{
  "type": "https://lol-match-history.local/errors/validation-failed",
  "title": "Unprocessable Entity",
  "status": 422,
  "detail": "Request payload failed validation.",
  "instance": "/api/v1/players/demo-puuid-.../sync-jobs",
  "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
  "code": "VALIDATION_FAILED",
  "errors": [
    { "field": "count", "code": "less_than_equal", "message": "Input should be less than or equal to 100" }
  ]
}
```
