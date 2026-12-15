# RiftReview — LoL Match History & Analytics API

REST API backend (Flask 3 + SQLAlchemy 2 + Redis + LightGBM) và giao diện Web (Next.js 15 + Tailwind CSS + BFF Proxy `/api/lol/*`) phục vụ tra cứu lịch sử đấu Liên Minh Huyền Thoại và phân tích hậu trận theo phong cách *Coachless Review*.

- **Phiên bản API:** `/api/v1` (OpenAPI 3.x + Swagger UI)
- **Nhóm thực hiện:** Vũ Hải Linh, Đinh Phúc Hưng (Kế hoạch Tuần 12–15 xem tại [`docs/task_assigned.md`](docs/task_assigned.md))

---

## Tính năng & Chuẩn thiết kế

- **OAuth 2.0 & JWT (`RS256` / `ES256`):** Cấp và thu hồi token (`POST /api/v1/oauth/tokens`, `POST /api/v1/oauth/revocations`, chỉ nhận `application/json`), quản lý `OAUTH_CLIENTS` qua `.env`, kiểm tra scope (`players:read`, `players:sync`, `matches:read`, `static:read`), object-level authorization (BOLA) trên `sync-jobs`, và thu hồi `jti` trên Redis (RFC 7009).
- **Chuẩn lỗi thống nhất RFC 9457:** Mọi lỗi `4xx`/`5xx` trả về `Content-Type: application/problem+json` kèm `traceId` (và header `X-Trace-Id`), không lộ stack trace.
- **Idempotency-Key (`UUIDv4`):** Chống tạo trùng job đồng bộ (`POST /api/v1/players/<puuid>/sync-jobs`), hỗ trợ replay `202` (`Idempotent-Replayed: true`), `409 Conflict` khi đang xử lý đồng thời, và `422` khi tái sử dụng key với payload khác.
- **Cursor-based (Keyset) Pagination:** Phân trang lịch sử đấu và danh sách bản vá bằng cursor Base64-URL ký HMAC (`SECRET_KEY`), tránh trùng/sót bản ghi.
- **Tích hợp Riot API & Data Dragon:** Hỗ trợ định tuyến 14 khu vực (`platform` / `asia` / `sea` / `europe` / `americas`), Token Bucket 2 tầng + xử lý `429 Retry-After`, lazy-fetch `match_timelines`, và cache Data Dragon có `ETag` / `304 Not Modified`.
- **Pipeline Machine Learning (LightGBM):** Crawler bot (`flask crawl-matches`), Feature Engineering (`initial_win_rate` 5 đường, scaling 3 pha, Leave-One-Match-Out chống target leakage), huấn luyện mô hình (`flask train-win-model`), suy luận đồ thị Win Probability theo từng sự kiện (`MM:SS`) & đóng góp người chơi (WPA%) trong `/matches/<matchId>/review`.
- **Next.js 15 BFF Proxy (`/api/lol/*`) & Giao diện Web:** Tự động cấp/cache/làm mới JWT `RS256` ở server-side (không lộ `client_secret` hay `RIOT_API_KEY` ra trình duyệt), xử lý CORS và chặn truy cập trực tiếp `/oauth/*`; hỗ trợ tra cứu Riot ID, hồ sơ người chơi, nút đồng bộ hiển thị đếm ngược cooldown 120s, lịch sử đấu phân trang cursor + bộ lọc (`queueId`, `championId`) và trang xem chi tiết hậu trận.
- **Chế độ chạy linh hoạt:** Hỗ trợ `DevLite` (SQLite + `fakeredis` + background thread, không cần cài Docker/Postgres/Redis) và `Dev`/`Prod` (PostgreSQL + Redis + RQ).

---

## Cấu trúc thư mục

```text
lol-match-history/
├── app/
│   ├── __init__.py          # Flask App Factory (create_app), logging & auto RSA keypair (Dev/Test)
│   ├── cli.py               # CLI: seed-demo, crawl-matches, train-win-model
│   ├── config.py            # DevConfig, DevLiteConfig, TestConfig, ProdConfig (nạp .env)
│   ├── constants.py         # Hằng số dùng chung & Redis key prefixes
│   ├── exceptions.py        # Lỗi miền ứng dụng ApiError (tách khỏi tầng HTTP)
│   ├── extensions.py        # SQLAlchemy, Flask-Migrate, Redis / FakeRedis
│   ├── logging_config.py    # Cấu hình logging vào database (app_logs) & TraceIdFilter
│   ├── models.py            # ORM Models (players, matches, match_participants, match_timelines, static_assets, app_logs)
│   ├── api/
│   │   ├── __init__.py      # Blueprint /api/v1 & Swagger UI
│   │   ├── auth.py          # Xác thực JWT RS256/ES256, scope & Redis jti revocation
│   │   ├── common.py        # Helper validate PUUID, query params & format dùng chung
│   │   ├── docs.py          # /api/v1/openapi.yaml & /api/v1/docs
│   │   ├── errors.py        # RFC 9457 error handler
│   │   ├── health.py        # GET /api/v1/health
│   │   ├── idempotency.py   # Xử lý Idempotency-Key trên Redis
│   │   ├── matches.py       # GET /api/v1/matches/<matchId>/review
│   │   ├── oauth.py         # POST /oauth/tokens & /oauth/revocations (JSON-only)
│   │   ├── pagination.py    # Keyset cursor encode/decode ký HMAC
│   │   ├── players.py       # GET /regions/.../players/... & GET /players/<puuid>/matches
│   │   ├── static_catalogs.py # GET /static-catalogs & GET /static-catalogs/<patch>
│   │   └── sync_jobs.py     # POST /players/<puuid>/sync-jobs & GET /sync-jobs/<jobId>
│   ├── services/
│   │   ├── crawler_service.py  # Snowball BFS crawler thu thập trận thật
│   │   ├── ddragon_service.py  # Data Dragon catalog, ETag & offline fallback
│   │   ├── player_service.py   # Tra cứu hồ sơ Redis -> DB -> Riot API
│   │   ├── riot_client.py      # Riot HTTP client, routing 14 khu vực & Token Bucket
│   │   ├── sync_service.py     # Đồng bộ bất đồng bộ, dedup match_id, RQ/thread worker
│   │   └── timeline_service.py # Lazy-fetch & chuẩn hóa Match-V5 Timeline
│   └── ml/
│       ├── features.py      # Trích xuất đặc trưng trận đấu & nội suy timestamp
│       ├── model.py         # Huấn luyện LightGBM & suy luận Match Review / WPA%
│       └── stats_store.py   # Thống kê kèo đường & scaling (Leave-One-Match-Out)
├── docs/
│   ├── openapi.yaml         # Hợp đồng OpenAPI 3.0.3
│   └── task_assigned.md     # Phân công công việc & backlog Tuần 12–15
├── frontend/                # Next.js 15 (App Router, TypeScript strict) + Tailwind CSS
│   ├── Dockerfile                          # Multi-stage standalone production image
│   ├── src/
│   │   ├── app/
│   │   │   ├── api/lol/[...path]/route.ts  # BFF Proxy (/api/lol/*), allowlist & CORS
│   │   │   ├── matches/[matchId]/page.tsx  # Trang phân tích hậu trận (/review)
│   │   │   ├── layout.tsx                  # Root layout & điều hướng
│   │   │   └── page.tsx                    # Trang tra cứu Riot ID & lịch sử đấu
│   │   ├── components/                     # SearchBar, ProfileCard, Filters, MatchCard, Review (WPA% & LaneMatchups)
│   │   ├── lib/
│   │   │   ├── server/bff-auth.ts          # Quản lý & làm mới JWT RS256 ở server-side
│   │   │   ├── api-client.ts               # Client gọi /api/lol/* chuẩn RFC 9457
│   │   │   └── lol-constants.ts            # Khu vực Riot, chế độ chơi & helper hiển thị
│   │   └── types/api.ts                    # TypeScript interfaces khớp OpenAPI
│   ├── .env.example                        # Biến môi trường server-side cho BFF
│   ├── next.config.ts
│   ├── package.json
│   └── tsconfig.json
├── migrations/              # Alembic database migrations
├── tests/
│   ├── integration/         # Kiểm thử bảo mật, RFC 9457, OAuth, Idempotency, Cursor & Edge cases
│   └── unit/                # Kiểm thử services, RiotClient, DDragon, ML, /review, Logging, CLI
├── Dockerfile               # Image Backend Flask + Gunicorn + RQ Worker + LightGBM
├── docker-entrypoint.sh     # Tự chạy Alembic migration & seed-demo tùy chọn khi khởi động
├── docker-compose.yml       # Trọn bộ 5 services: Postgres 15, Redis 7, API, RQ Worker, Next.js 15
├── .env.example             # File mẫu biến môi trường
├── requirements.txt
└── pytest.ini
```

---

## 1. Yêu cầu & Cài đặt

- Python `3.11+`
- Node.js `20+` & `npm` *(cho giao diện Frontend Next.js 15)*
- Docker *(hoặc PostgreSQL `15+` & Redis `7+` cài trực tiếp — tùy chọn nếu chỉ chạy chế độ `devlite`)*

### Backend (Flask)

```bash
cd lol-match-history

# Tạo và kích hoạt virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Cài đặt dependencies
pip install -r requirements.txt
```

### Frontend (Next.js 15)

```bash
cd lol-match-history/frontend
npm install
```

---

## 2. Cấu hình môi trường

### Backend (`.env`)

```bash
cd lol-match-history
cp .env.example .env
```

Mở `.env` và điền tối thiểu các giá trị bắt buộc:
- `APP_ENV`: `devlite` (SQLite + FakeRedis) hoặc `dev` / `prod` (PostgreSQL + Redis).
- `SECRET_KEY`: chuỗi bí mật ngẫu nhiên mạnh.
- `OAUTH_CLIENTS`: JSON định nghĩa `client_id`, `secret` và `scopes` (xem mẫu trong `.env.example`).
- `RIOT_API_KEY`: API key của Riot *(nếu muốn đồng bộ dữ liệu thật từ Riot API)*.

### Frontend BFF (`frontend/.env.local`)

```bash
cd lol-match-history/frontend
cp .env.example .env.local
```

Điền `BACKEND_CLIENT_SECRET` khớp với `secret` của `demo-client` trong `OAUTH_CLIENTS` ở backend.

---

## 3. Chạy Database & Migration

### Cách A: Chế độ `devlite` (SQLite + FakeRedis — nhanh, không cần Docker)

```bash
cd lol-match-history
source .venv/bin/activate

# Khởi tạo / cập nhật toàn bộ bảng vào instance/devlite.db
flask --app "app:create_app('devlite')" db upgrade
```

### Cách B: Chế độ `dev` / `prod` (PostgreSQL + Redis)

1. **Khởi động PostgreSQL & Redis:**

```bash
# Chạy mới bằng Docker
docker run -d --name rift-pg -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=lol_match_history -p 5432:5432 postgres:15
docker run -d --name rift-redis -p 6379:6379 redis:7

# Nếu container đã tồn tại từ lần chạy trước (đang dừng), chỉ cần start lại:
docker start rift-pg rift-redis
```

*(Hoặc nếu dùng PostgreSQL/Redis cài trực tiếp trên Linux: `sudo systemctl start postgresql redis-server`.)*

2. **Cập nhật `.env` trỏ tới Postgres & Redis:**

```env
APP_ENV=dev
DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/lol_match_history
REDIS_URL=redis://localhost:6379/0
```

3. **Chạy Alembic migration để tạo/cập nhật bảng:**

```bash
cd lol-match-history
source .venv/bin/activate
flask --app app:create_app db upgrade
```

---

## 4. Seed dữ liệu & Huấn luyện ML Model

```bash
cd lol-match-history
source .venv/bin/activate

# (DevLite) Seed dữ liệu demo: 1 player + 10 trận + timeline + static catalog
flask --app "app:create_app('devlite')" seed-demo

# (Dev/Postgres) Seed dữ liệu demo lên PostgreSQL
flask --app app:create_app seed-demo

# Xóa toàn bộ dữ liệu demo khi cần reset
flask --app app:create_app clear-demo
```

*(Tùy chọn — dùng dữ liệu thật từ Riot API & huấn luyện LightGBM):*

```bash
# Thu thập trận đấu xếp hạng thật kèm timeline từ Riot API
flask --app app:create_app crawl-matches --region vn2 --target 50

# Huấn luyện mô hình LightGBM Win Probability và lưu ra instance/ml/win_prob_model.pkl
flask --app app:create_app train-win-model
```

---

## 5. Khởi động Service

### Chế độ Docker Compose (Khởi chạy 1 lệnh toàn bộ 5 services — khuyến nghị)

Phù hợp dựng sạch trên máy mới trong `< 3 phút` gồm **PostgreSQL 15 + Redis 7 + Flask API (Gunicorn + LightGBM đóng gói sẵn) + RQ Worker (`sync`) + Next.js 15**:

```bash
cd lol-match-history

# Dựng và khởi chạy toàn bộ 5 container (tự động chạy Alembic migration + seed-demo)
docker compose up --build -d

# Kiểm tra trạng thái & healthcheck của cả 5 container
docker compose ps
curl http://127.0.0.1:5000/api/v1/health

# Xem log khi cần
docker compose logs -f api worker frontend

# Tắt hệ thống (thêm -v nếu muốn xóa sạch volume DB/Redis)
docker compose down
```

- Web UI: `http://localhost:3000` *(có sẵn dữ liệu demo `Player1#VN2` nếu `SEED_DEMO_ON_START=true`, hoặc tra cứu tài khoản thật khi cấu hình `RIOT_API_KEY` trong `.env`)*.
- Swagger UI: `http://127.0.0.1:5000/api/v1/docs`.
- **Chế độ dự phòng offline (`DevLite`):** Khi máy không bật Docker, chỉ cần chạy **Chế độ `devlite`** ở bên dưới (`SQLite + FakeRedis + Thread`), dữ liệu demo khôi phục tức thì bằng `flask --app "app:create_app('devlite')" seed-demo`.

### Chế độ `devlite` (1 terminal backend + 1 terminal frontend)

```bash
# Terminal 1: Flask API server (http://127.0.0.1:5000)
cd lol-match-history && source .venv/bin/activate
flask --app "app:create_app('devlite')" run --debug

# Terminal 2: Next.js Frontend + BFF Proxy (http://localhost:3000)
cd lol-match-history/frontend
npm run dev
```

### Chế độ `dev` (PostgreSQL + Redis + RQ Worker)

```bash
# Terminal 1: Flask API server
cd lol-match-history && source .venv/bin/activate
flask --app app:create_app run --debug

# Terminal 2: RQ worker xử lý hàng đợi "sync" (bắt buộc khi SYNC_MODE=rq)
cd lol-match-history && source .venv/bin/activate
rq worker --url redis://localhost:6379/0 sync

# Terminal 3: Next.js Frontend + BFF Proxy
cd lol-match-history/frontend
npm run dev
```

### Tài liệu API (Swagger UI)

Sau khi backend khởi động:
- **Swagger UI:** `http://127.0.0.1:5000/api/v1/docs/` (hoặc `http://127.0.0.1:5000/docs`)
- **OpenAPI YAML:** `http://127.0.0.1:5000/api/v1/openapi.yaml`

### Biến môi trường Frontend BFF (`frontend/.env.local`, chỉ đọc ở server-side)

| Biến | Mặc định | Mô tả |
| :--- | :--- | :--- |
| `BACKEND_API_URL` | `http://127.0.0.1:5000` | Địa chỉ Flask API backend |
| `BACKEND_CLIENT_ID` | `demo-client` | OAuth `client_id` của BFF |
| `BACKEND_CLIENT_SECRET` | *(bắt buộc)* | OAuth `client_secret` giữ kín ở server-side |
| `BACKEND_OAUTH_SCOPES` | `players:read players:sync matches:read static:read` | Danh sách scope yêu cầu khi cấp JWT `RS256` |
| `BFF_ALLOWED_ORIGINS` | *(tùy chọn)* | Danh sách origin cho phép CORS (phân tách bằng dấu phẩy) |

---

## 6. Logging vào Database (`app_logs`) & Truy vết (`X-Trace-Id`)

Log ứng dụng (`app.*`, bao gồm access log `app.http` và exception stack trace) được ghi trực tiếp vào bảng **`app_logs`** trong database qua `DatabaseLogHandler` (không in log ứng dụng ra `stdout` terminal), kèm `trace_id` khớp với header `X-Trace-Id` và trường `traceId` trong lỗi RFC 9457.

```bash
# Xem 20 dòng log mới nhất trên PostgreSQL (Docker)
docker exec -it rift-pg psql -U postgres -d lol_match_history -c \
  "SELECT id, created_at, level, method, path, status_code, duration_ms, subject, trace_id, message FROM app_logs ORDER BY id DESC LIMIT 20;"

# Xem log trên SQLite (devlite)
sqlite3 instance/devlite.db \
  "SELECT id, created_at, level, method, path, status_code, message FROM app_logs ORDER BY id DESC LIMIT 20;"

# Hoặc dùng flask shell (áp dụng cho cả Postgres & SQLite)
flask --app app:create_app shell -c "
from sqlalchemy import select
from app.extensions import db
from app.models import AppLog
for r in db.session.execute(select(AppLog).order_by(AppLog.id.desc()).limit(20)).scalars():
    print(r.created_at, r.level, r.method, r.path, r.status_code, r.trace_id, r.message)
"
```

---

## Các biến môi trường chính (`.env`)

| Biến | Mặc định | Mô tả |
| :--- | :--- | :--- |
| `APP_ENV` | `devlite` | Chọn cấu hình: `devlite`, `dev`, `test`, `prod` |
| `LOG_LEVEL` | `INFO` (`WARNING` ở `test`) | Mức độ log hệ thống (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `LOG_TO_DB` | `true` (`false` ở `test`) | Bật/tắt ghi log vào bảng `app_logs` trong database |
| `LOG_DB_LEVEL` | `INFO` | Mức log tối thiểu được lưu vào bảng `app_logs` |
| `SECRET_KEY` | *(bắt buộc trong `.env`)* | Khóa ký HMAC cho cursor pagination (không commit lên Git) |
| `OAUTH_CLIENTS` | `{}` | Chuỗi JSON ánh xạ `client_id` → `{secret, scopes}` (xem `.env.example`) |
| `DATABASE_URL` | `sqlite:///instance/devlite.db` | Chuỗi kết nối SQLAlchemy |
| `REDIS_URL` | `redis://localhost:6379/0` | Chuỗi kết nối Redis |
| `USE_FAKE_REDIS` | `false` (`true` ở `devlite`/`test`) | Dùng `fakeredis` thay cho Redis server |
| `RIOT_API_KEY` | `""` | Riot Games API Key (giữ ở backend, không lộ ra client) |
| `ENABLE_DEV_OAUTH` | `true` (`false` ở `prod`) | Bật endpoint cấp/thu hồi JWT nội bộ `/api/v1/oauth/*` |
| `GOOGLE_OAUTH_ENABLED` | `false` (`true` ở `prod`) | Bật xác thực Google OIDC ID Token (JWKS) và `/api/v1/oauth/google/*` |
| `GOOGLE_CLIENT_ID` | `""` | Google OAuth Client ID (dùng để verify `aud` của ID Token) |
| `GOOGLE_CLIENT_SECRET` | `""` | Google OAuth Client Secret (dùng cho `/api/v1/oauth/google/callback`) |
| `GOOGLE_REDIRECT_URI` | `http://127.0.0.1:5000/api/v1/oauth/google/callback` | Callback URL đã đăng ký trên Google Cloud Console |
| `OAUTH_ALLOWED_NEXT_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Allowlist các Frontend origin được phép nhận redirect `ticket` sau Google login |
| `JWT_JWKS_URL` | `https://www.googleapis.com/oauth2/v3/certs` *(ở `prod`)* | JWKS endpoint xác thực chữ ký token từ IdP bên ngoài khi tắt Dev OAuth |
| `SYNC_COOLDOWN_SEC` | `120` | Thời gian chờ giữa 2 lần đồng bộ của cùng 1 `puuid` (giây) |
| `ML_MODEL_PATH` | `instance/ml/win_prob_model.pkl` | Đường dẫn file mô hình LightGBM đã huấn luyện |

---

## Danh sách Endpoint (`/api/v1`)

| Method & Path | Scope | Mô tả |
| :--- | :--- | :--- |
| `GET /api/v1/health` | Public | Kiểm tra trạng thái Flask app, DB và Redis |
| `POST /api/v1/oauth/tokens` | Client Creds | Cấp JWT `RS256` (`grant_type=client_credentials`, chỉ nhận `application/json`) |
| `POST /api/v1/oauth/revocations` | Client Creds | Thu hồi JWT theo `jti` (RFC 7009, chỉ nhận `application/json`) |
| `GET /api/v1/oauth/google/login` | Public | Bắt đầu đăng nhập Google OAuth (`302` redirect hoặc `?mode=json`, lưu `state`/`nonce` trên Redis) |
| `GET /api/v1/oauth/google/callback` | Public | Đổi `code` lấy Google ID Token, verify JWKS + `nonce` và cấp `ticket` / Bearer token cho Production |
| `POST /api/v1/oauth/google/exchange` | Public | Đổi one-time `ticket` (TTL 60s) từ Next.js BFF lấy phiên đăng nhập Google an toàn |
| `GET /api/v1/regions/<region>/players/<gameName>/<tagLine>` | `players:read` | Tra cứu hồ sơ Riot ID (Redis → DB → Riot API) kèm trạng thái cooldown |
| `POST /api/v1/players/<puuid>/sync-jobs` | `players:sync` | Tạo job đồng bộ bất đồng bộ (hỗ trợ `Idempotency-Key` & cooldown 120s) |
| `GET /api/v1/sync-jobs/<jobId>` | `players:sync` | Kiểm tra trạng thái job đồng bộ (`createdBy == sub`) |
| `GET /api/v1/players/<puuid>/matches` | `matches:read` | Danh sách lịch sử đấu phân trang cursor + lọc `queueId`, `championId` + `summary` |
| `GET /api/v1/matches/<matchId>/review` | `matches:read` | Chi tiết hậu trận 10 người, lazy-fetch `timeline` & `analytics` (LightGBM / WPA%) |
| `GET /api/v1/static-catalogs` | `static:read` | Liệt kê các bản vá static catalog phân trang cursor |
| `GET /api/v1/static-catalogs/<patch>` | `static:read` | Danh mục tướng/trang bị/ngọc từ Data Dragon (hỗ trợ `latest`, `ETag` & `304`) |

---

## 7. Chạy Test & Kiểm tra chất lượng

```bash
cd lol-match-history
source .venv/bin/activate

# Chạy toàn bộ unit & integration tests backend (107 tests)
pytest

# Kiểm tra độ phủ mã nguồn theo ngưỡng nghiệm thu (>= 85%)
pytest --cov=app/api --cov=app/services --cov-fail-under=85

# Kiểm tra TypeScript strict và production build cho Frontend Next.js 15
cd frontend
npm run typecheck
npm run build
```
