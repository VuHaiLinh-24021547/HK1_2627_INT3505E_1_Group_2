# Tài liệu Dành cho API Consumers, Hướng dẫn Tích hợp & Định hướng Phát triển — RiftReview API (`/api/v1`)

---

## 1. Giá trị cho API Consumers, Trường hợp Sử dụng & Chỉ số Đánh giá Thành công

### 1.1 Giá trị cốt lõi mang lại cho API Consumers
Thay vì mỗi ứng dụng phải tự xin Riot API Key, tự xử lý định tuyến 14 khu vực, tự quản lý Rate Limit (`20 req/1s`, `100 req/120s`), chuẩn hóa dữ liệu Match-V5 đồ sộ và tự xây dựng mô hình phân tích trận đấu, **RiftReview API** cung cấp một lớp dịch vụ thống nhất với 5 giá trị trực tiếp:

1. **Đơn giản hóa tích hợp Riot API:** Gom 3 bước gọi Riot (`Account-V1` → `Summoner-V4` → `League-V4`) và định tuyến `platform`/`regional` (`sea`, `asia`, `europe`, `americas`) vào một endpoint duy nhất `GET /api/v1/regions/{region}/players/{gameName}/{tagLine}`.
2. **Giảm tải & An toàn khi đồng bộ (Async + Idempotency + Cooldown):** Cơ chế `202 Accepted` + `Idempotency-Key` + `120s cooldown` ngăn trùng lặp job khi retry mạng và bảo vệ hạn mức Riot API.
3. **Phân tích hậu trận sẵn sàng dùng ngay (ML-Ready Analytics):** Endpoint `GET /api/v1/matches/{matchId}/review` trả về đồng thời bảng điểm 10 người, timeline chuẩn hóa theo phút, bản đồ sự kiện và đầu ra **LightGBM Win Probability + WPA%** (`highlights`, `playerContributions`).
4. **Tối ưu băng thông & Trải nghiệm Frontend:** Phân trang keyset cursor ký HMAC (không trùng/sót khi có trận mới), cache hồ sơ Redis (`300s`), lazy-fetch timeline và `ETag`/`304 Not Modified` cho Static Catalogs.
5. **Chuẩn hóa Bảo mật & Lỗi:** OAuth 2.0 `RS256`/Google OIDC JWKS, phân quyền theo `scope`, lỗi chuẩn **RFC 9457** (`application/problem+json`) kèm `X-Trace-Id` giúp consumer debug nhanh theo từng request.

---

### 1.2 Các Trường hợp Sử dụng (Use Cases) tiêu biểu

| Đối tượng Consumer | Trường hợp sử dụng | Các Endpoint sử dụng chính |
| :--- | :--- | :--- |
| **Web / Mobile App tra cứu LMHT** *(như Next.js 15 BFF trong project)* | Tra cứu Riot ID, hiển thị rank, nút đồng bộ có đếm ngược cooldown, lọc lịch sử đấu theo tướng/chế độ và xem biểu đồ Win Probability + Minimap. | `POST /oauth/tokens`, `GET /regions/.../players/...`, `POST /players/.../sync-jobs`, `GET /players/.../matches`, `GET /matches/.../review`, `GET /static-catalogs/latest` |
| **Nền tảng Coaching / Esports Analytics** | Phân tích bước ngoặt trận đấu (`highlights`), đo đóng góp từng tuyển thủ (`combatImpact`, `objectiveImpact`, `laningImpact`) và kèo đi đường (`laneMatchups`). | `GET /players/{puuid}/matches`, `GET /matches/{matchId}/review` |
| **Discord Bot / Overlay In-game** | Lệnh tra cứu nhanh rank/phong độ gần nhất (`summary`: `winRate`, `avgKda`, `avgCsPerMin`) và lịch sử 5 trận gần đây. | `GET /regions/.../players/...`, `GET /players/{puuid}/matches?limit=5` |
| **Hệ thống Data Pipeline / Nghiên cứu ML** | Đồng bộ dữ liệu trận đấu định kỳ, theo dõi trạng thái job bất đồng bộ và đối chiếu ID tướng/trang bị theo từng bản vá. | `POST /players/{puuid}/sync-jobs`, `GET /sync-jobs/{jobId}`, `GET /static-catalogs` |

---

### 1.3 Chỉ số Đánh giá Thành công (Success Metrics, KPIs & SLOs)

| Nhóm chỉ số | Chỉ số đo lường | Mục tiêu (SLO / KPI) | Nguồn đo trong hệ thống |
| :--- | :--- | :--- | :--- |
| **Hiệu năng (Latency)** | `p50` / `p95` của API đọc dữ liệu (`matches`, `players`, `static`) | `p50 <= 50 ms`, `p95 <= 250 ms` | Prometheus `riftreview_http_request_duration_seconds_bucket` |
| **Độ tin cậy (Reliability)** | Tỷ lệ lỗi hệ thống `5xx` (Error Rate) | `< 0.5%` tổng request (`99.5%+` success) | Prometheus `riftreview_http_errors_total{error_class="5xx"}` |
| **Khả năng mở rộng** | Throughput đồng thời ở tải trung bình | `>= 70 req/s` (đã đo `75.96 req/s` ở 30 VUs) | Locust (`tests/load/locustfile.py`) |
| **Hiệu quả Cache** | Tỷ lệ `304 Not Modified` trên `static-catalogs` & hit rate Redis `players` | `>= 80%` request lặp lại trả `304` hoặc hit Redis | `app_logs` (`status_code=304`) & Redis hit ratio |
| **Chất lượng ML** | Độ chính xác xác suất thắng trên tập validation | `LogLoss < 0.65`, `ROC-AUC >= 0.75` khi đủ dữ liệu | `analytics.modelMetrics` (`train-win-model`) |
| **Trải nghiệm tích hợp** | Thời gian tích hợp từ lúc nhận credentials đến khi gọi thành công API đầu tiên | `< 15 phút` qua Quickstart + Swagger UI + Postman | Swagger (`/api/v1/docs/`) & Postman Collection |

---

## 2. Quickstart Guide, Authentication & Workflow Tích hợp

### 2.1 Quickstart Guide (Gọi API trong 3 bước)

Giả sử RiftReview API đã được triển khai tại `BASE_URL` (`http://127.0.0.1:5000/api/v1` hoặc `https://api.riftreview.dev/api/v1`):

1. **Xác thực lấy JWT (`POST /oauth/tokens`):**
```bash
export BASE_URL="http://127.0.0.1:5000/api/v1"
TOKEN=$(curl -s -X POST "$BASE_URL/oauth/tokens" \
  -H "Content-Type: application/json" \
  -d '{"grant_type":"client_credentials","client_id":"demo-client","client_secret":"<your-secret>"}' \
  | python3 -c "import sys, json; print(json.load(sys.stdin)['access_token'])")
```

2. **Tra cứu Player → Sync trận mới → Xem lịch sử & Phân tích hậu trận:**
```bash
# Tra cứu PUUID
PUUID=$(curl -s "$BASE_URL/regions/vn2/players/Player1/VN2" \
  -H "Authorization: Bearer $TOKEN" \
  | python3 -c "import sys, json; print(json.load(sys.stdin)['puuid'])")

# Lấy trận gần nhất & gọi /review
MATCH_ID=$(curl -s "$BASE_URL/players/$PUUID/matches?limit=1" \
  -H "Authorization: Bearer $TOKEN" \
  | python3 -c "import sys, json; print(json.load(sys.stdin)['data'][0]['matchId'])")

curl -s "$BASE_URL/matches/$MATCH_ID/review?focusPuuid=$PUUID" \
  -H "Authorization: Bearer $TOKEN"
```

3. **Ví dụ tích hợp qua SDK (`RiftReviewClient`):**
```typescript
const sdk = new RiftReviewClient({
  baseUrl: "https://api.riftreview.dev/api/v1",
  clientId: process.env.RIFT_CLIENT_ID!,
  clientSecret: process.env.RIFT_CLIENT_SECRET!,
});

const player = await sdk.players.getByRiotId("vn2", "Player1", "VN2");
if (player.canSync) {
  const job = await sdk.syncJobs.create(player.puuid, { region: "vn2", count: 10 });
  await sdk.syncJobs.pollUntilFinished(job.jobId);
}
const matches = await sdk.players.listMatches(player.puuid, { limit: 5 });
const review = await sdk.matches.getReview(matches.data[0].matchId, { focusPuuid: player.puuid });
```

- **Swagger UI:** `http://127.0.0.1:5000/api/v1/docs/`
- **Postman Collection:** [`postman/riftreview_api_v1.postman_collection.json`](../postman/riftreview_api_v1.postman_collection.json)

---

### 2.2 Hướng dẫn Authentication

Hệ thống hỗ trợ 2 chế độ xác thực tùy môi trường:

#### A. Môi trường Dev / Test (OAuth 2.0 `client_credentials` — JWT `RS256`)
Dành cho giao tiếp Server-to-Server (như BFF Proxy). Client gửi `client_id` & `client_secret` (qua JSON body hoặc HTTP Basic Auth) tới `POST /api/v1/oauth/tokens`:

```bash
curl -s -X POST "http://127.0.0.1:5000/api/v1/oauth/tokens" \
  -H "Content-Type: application/json" \
  -d '{
    "grant_type": "client_credentials",
    "client_id": "demo-client",
    "client_secret": "<secret-from-.env>",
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

#### B. Môi trường Production (`ProdConfig` — Google OIDC / JWKS)
Ở Production, endpoint `/oauth/tokens` nội bộ bị tắt (`404 OAUTH_ENDPOINT_DISABLED`), thay bằng luồng **Google OAuth 2.0 / OIDC**:
1. Chuyển hướng người dùng tới `GET /api/v1/oauth/google/login?next=https://your-frontend.com/auth/callback`.
2. Sau khi đăng nhập Google, backend xác thực chữ ký via Google JWKS (`https://www.googleapis.com/oauth2/v3/certs`), kiểm tra `state`/`nonce` trên Redis và chuyển hướng về `next?ticket=<one-time-ticket>`.
3. Server của consumer gọi `POST /api/v1/oauth/google/exchange` với `{"ticket": "<one-time-ticket>"}` để nhận `access_token` (Google ID Token) và thông tin `user`.

**Quy tắc gửi Token & Thu hồi:**
- Mọi request tới API nghiệp vụ **bắt buộc** gửi qua header `Authorization: Bearer <access_token>` (cấm truyền qua `?access_token=...` — trả `401 TOKEN_IN_QUERY_FORBIDDEN`).
- Khi đăng xuất hoặc lộ token, gọi `POST /api/v1/oauth/revocations` (RFC 7009) để chặn `jti` trên Redis.

---

### 2.3 Ví dụ Request / Response các Endpoint chính

#### 1) Tra cứu hồ sơ người chơi theo Riot ID (`scope: players:read`)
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
  "summonerLevel": 240,
  "rank": { "tier": "EMERALD", "division": "II", "lp": 64, "wins": 42, "losses": 38 },
  "canSync": true,
  "cooldownRemainingSec": 0
}
```

#### 2) Tạo Sync Job bất đồng bộ (`scope: players:sync`)
```bash
curl -i -X POST "http://127.0.0.1:5000/api/v1/players/$PUUID/sync-jobs" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: 550e8400-e29b-41d4-a716-446655440000" \
  -d '{"region": "vn2", "count": 5}'
```
**Response (`202 Accepted`, header `Location: /api/v1/sync-jobs/<jobId>`):**
```json
{
  "jobId": "8f2a9d4c1b7e40a1b5f2a3c4d5e6f708",
  "status": "queued",
  "puuid": "demo-puuid-player1-vn2-00000000000000000000000000000000000000000001",
  "region": "vn2",
  "count": 5,
  "createdAt": "2026-12-15T10:30:00Z"
}
```

#### 3) Chuẩn lỗi RFC 9457 (Ví dụ khi gọi sync trong thời gian cooldown `429`)
```json
{
  "type": "https://lol-match-history.local/errors/sync-cooldown-active",
  "title": "Too Many Requests",
  "status": 429,
  "detail": "Vui lòng đợi thêm 118 giây trước khi đồng bộ lại.",
  "instance": "/api/v1/players/demo-puuid-.../sync-jobs",
  "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
  "code": "SYNC_COOLDOWN_ACTIVE",
  "retryAfterSeconds": 118
}
```

---

### 2.4 Workflow Tích hợp End-to-End (Dành cho Client / BFF)

```mermaid
flowchart LR
    A["1. Auth: POST /oauth/tokens<br/>(hoặc Google OIDC Exchange)"] --> B["2. Lookup Player:<br/>GET /regions/{region}/players/{name}/{tag}"]
    B --> C{"canSync == true?"}
    C -- Yes --> D["3. Trigger Sync (UUIDv4 Idempotency-Key):<br/>POST /players/{puuid}/sync-jobs -> 202"]
    D --> E["4. Poll Status:<br/>GET /sync-jobs/{jobId} -> finished"]
    C -- No (Cooldown) --> F["5. Fetch History (Cursor):<br/>GET /players/{puuid}/matches?limit=10"]
    E --> F
    F --> G["6. Match Review + Assets:<br/>GET /matches/{matchId}/review<br/>+ GET /static-catalogs/latest (ETag 304)"]
```

**Lưu ý triển khai cho Consumer:**
- **Cache token:** Lưu `access_token` ở server-side và tự làm mới trước khi hết hạn (`expires_in - 30s`).
- **Retry an toàn:** Khi gặp timeout mạng ở bước `3`, giữ nguyên `Idempotency-Key` khi gọi lại để nhận replay `202` thay vì tạo job trùng; khi gặp `429`, đọc header `Retry-After` để đếm ngược trên UI.
- **Tải tĩnh hiệu quả:** Lưu `ETag` của `/static-catalogs/latest` và gửi kèm `If-None-Match` ở các lần sau để nhận `304 Not Modified`.

---

## 3. Đề xuất Hướng Phát triển Tiếp theo & Mô hình Cung cấp Dịch vụ (Public API)

### 3.1 Lộ trình phát triển kỹ thuật (Next Steps)
1. **Tối ưu Hiệu năng & Caching sâu hơn:**
   - Cache kết quả `summary` trên Redis theo `(puuid, queueId, championId)` (TTL 5 phút, xóa khi `sync-job` hoàn tất) để giảm tail latency của `GET /players/{puuid}/matches`.
   - Cache đầu ra `analytics` của `GET /matches/{matchId}/review` trên Redis (24h) vì dữ liệu trận đấu đã kết thúc là bất biến.
   - Đóng gói `Dockerfile` + `docker-compose.yml` hoàn chỉnh (Flask Gunicorn + RQ Worker + PostgreSQL + Redis + Prometheus + Jaeger + Next.js).
2. **Mở rộng Tính năng Phân tích & Dữ liệu:**
   - **Champion Mastery & Live Game (Spectator-V5):** Thêm hồ sơ thông thạo tướng và trạng thái trận đang đánh.
   - **Webhook Notification cho `sync-jobs`:** Cho phép consumer đăng ký `webhookUrl` (ký HMAC) để nhận callback khi sync xong thay vì polling liên tục.
   - **Nâng cấp ML Model:** Thu thập thêm dữ liệu đa bậc rank (`crawl-matches`) và bổ sung feature về tầm nhìn (`wardsPlaced`), phép bổ trợ và mục tiêu lớn tiếp theo.
3. **Nâng cao Kiểm thử & Vận hành:**
   - Bổ sung E2E test trình duyệt (Playwright) cho Next.js UI + BFF Proxy và test tích hợp với RQ worker + PostgreSQL thật trong CI/CD (GitHub Actions).

---

### 3.2 Mô hình Cung cấp Dịch vụ cho Public API (SaaS / API-as-a-Product)

Nếu mở rộng RiftReview thành **Public API** thương mại cho các nhà phát triển bên thứ ba, có thể áp dụng mô hình **Freemium + Tiered Rate Limit & Quota**:

| Gói dịch vụ (Tier) | Đối tượng | Hạn mức (Rate Limit & Quota) | Tính năng mở khóa |
| :--- | :--- | :--- | :--- |
| **Free / Sandbox** | Sinh viên, Hackathon, dự án cá nhân | • `30 req/phút` / `1,000 req/ngày`<br>• Cooldown sync: `300s` | Tra cứu Player, Match History, Static Catalogs (`heuristic` analytics). |
| **Pro (Pay-per-month)** | Ứng dụng web/mobile, Discord Bot | • `300 req/phút` / `50,000 req/ngày`<br>• Cooldown sync: `60s` | Toàn bộ endpoint + **LightGBM Win Probability & WPA%**, Priority RQ Queue, `ETag` CDN. |
| **Enterprise / Esports** | Nền tảng coaching, đội tuyển, giải đấu | • Custom SLA `99.9%` & Dedicated Rate Limit<br>• Cooldown sync tùy chỉnh | Webhook `sync-jobs`, truy vấn bulk analytics, xuất dữ liệu ML/CSV và hỗ trợ tích hợp riêng. |

**Cơ chế kỹ thuật sẵn có để thương mại hóa ngay:**
- **Consumer Portal & Self-Service OAuth:** Cho phép developer tự đăng ký tài khoản (qua Google OIDC), tạo `client_id` / `client_secret` và chọn gói cước.
- **Metering & Billing theo `sub` / `client_id`:** Tận dụng cột `subject` trong bảng `app_logs` và Redis rate limiter (`app/api/rate_limit.py`) để đếm quota theo `g.auth["sub"]` thay vì chỉ theo IP, đồng thời xuất metric sử dụng theo từng gói qua Prometheus.
