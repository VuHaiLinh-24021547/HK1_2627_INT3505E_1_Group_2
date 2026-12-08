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
│   ├── logging_config.py    # Cấu hình basic logging & TraceIdFilter theo từng request
│   ├── models.py            # ORM Models (players, matches, match_participants, match_timelines, static_assets)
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
│   ├── src/
│   │   ├── app/
│   │   │   ├── api/lol/[...path]/route.ts  # BFF Proxy (/api/lol/*), allowlist & CORS
│   │   │   ├── matches/[matchId]/page.tsx  # Trang phân tích hậu trận (/review)
│   │   │   ├── layout.tsx                  # Root layout & điều hướng
│   │   │   └── page.tsx                    # Trang tra cứu Riot ID & lịch sử đấu
│   │   ├── components/                     # SearchBar, ProfileCard (Cooldown), Filters, MatchCard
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
├── .env.example             # File mẫu biến môi trường
├── requirements.txt
└── pytest.ini
```

---

## Yêu cầu & Cài đặt

- Python `3.11+`
- Node.js `20+` & `npm` *(cho giao diện Frontend Next.js 15)*
- PostgreSQL `15+` & Redis `7+` *(tùy chọn — mặc định chế độ `devlite` dùng SQLite + `fakeredis`)*

```bash
cd lol-match-history

# 1. Tạo và kích hoạt virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Cài đặt dependencies
pip install -r requirements.txt

# 3. Tạo file .env từ file mẫu và điền SECRET_KEY, OAUTH_CLIENTS (và RIOT_API_KEY nếu gọi Riot API thật)
cp .env.example .env
```

---

## Chạy ứng dụng (Local)

### 1. Chế độ `devlite` (Mặc định — không cần Postgres/Redis)

```bash
# Khởi tạo / cập nhật schema database (instance/devlite.db)
flask --app "app:create_app('devlite')" db upgrade

# (Tùy chọn) Seed dữ liệu mẫu offline để test nhanh không cần Riot API Key
flask --app "app:create_app('devlite')" seed-demo

# Chạy Flask development server
flask --app "app:create_app('devlite')" run --debug
```

### 2. Chế độ `dev` (PostgreSQL + Redis + RQ)

1. **Khởi động PostgreSQL và Redis** (nếu chưa chạy — tránh lỗi `Connection refused` ở cổng `5432`):

```bash
# Cách A: Dịch vụ cài trực tiếp trên Linux
sudo systemctl start postgresql redis-server
sudo -u postgres psql -c "ALTER USER postgres WITH PASSWORD 'postgres';"
sudo -u postgres createdb lol_match_history

# Cách B: Chạy nhanh bằng Docker
sudo docker run -d --name rift-pg -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=lol_match_history -p 5432:5432 postgres:15
sudo docker run -d --name rift-redis -p 6379:6379 redis:7
```

2. **Cấu hình `.env`** với `APP_ENV=dev`, `DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/lol_match_history`, `REDIS_URL=redis://localhost:6379/0`, `SECRET_KEY`, `OAUTH_CLIENTS`, `RIOT_API_KEY`.

3. **Chạy migration, Flask server và RQ Worker:**

```bash
# Tạo bảng trên PostgreSQL
flask --app app:create_app db upgrade

# Terminal 1: Chạy Flask API server
flask --app app:create_app run --debug

# Terminal 2: Chạy RQ worker xử lý hàng đợi "sync" (bắt buộc khi SYNC_MODE=rq)
rq worker --url redis://localhost:6379/0 sync
```

### 3. Chế độ `prod` (Production — WSGI + PostgreSQL + Redis + RQ + Google OIDC)

Ở chế độ `prod` (`ProdConfig`), hệ thống tự động siết chặt bảo mật so với `dev`/`devlite`:
- Tắt `DEBUG` và tắt `FakeRedis` (`USE_FAKE_REDIS=false`, bắt buộc kết nối PostgreSQL & Redis thực).
- **Vô hiệu hóa hoàn toàn endpoint cấp token nội bộ** (`ENABLE_DEV_OAUTH=false` → `/api/v1/oauth/tokens` và `/api/v1/oauth/revocations` trả `404`).
- **Bật xác thực người dùng qua Google OAuth 2.0 / OIDC (`GOOGLE_OAUTH_ENABLED=true`):** Backend xác minh chữ ký bất đối xứng `RS256` trực tiếp từ Google JWKS (`https://www.googleapis.com/oauth2/v3/certs`), kiểm tra `aud`, `iss`, `email_verified`, chống replay bằng `state`/`nonce` trên Redis và trao đổi phiên với Next.js BFF qua one-time `ticket` (TTL 60s). *(Hoặc xác thực qua IdP ngoài bằng `JWT_JWKS_URL`).*

1. **Thiết lập Google Cloud Console (OAuth 2.0 Client ID — Web Application):**
   - **Authorized redirect URIs:** `https://<api-domain>/api/v1/oauth/google/callback` *(hoặc `http://127.0.0.1:5000/api/v1/oauth/google/callback` khi thử nghiệm `prod` local)*.

2. **Cấu hình file `lol-match-history/.env` cho `prod`:**

```dotenv
APP_ENV=prod
LOG_LEVEL=INFO
SECRET_KEY=<sinh-khoa-ngau-nhien-64-hex-bang-python-secrets.token_hex(32)>

DATABASE_URL=postgresql+psycopg2://postgres:<strong-db-password>@localhost:5432/lol_match_history
REDIS_URL=redis://localhost:6379/0
RIOT_API_KEY=RGAPI-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

GOOGLE_OAUTH_ENABLED=true
GOOGLE_CLIENT_ID=<your-google-client-id>.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=<your-google-client-secret>
GOOGLE_REDIRECT_URI=http://127.0.0.1:5000/api/v1/oauth/google/callback
OAUTH_ALLOWED_NEXT_ORIGINS=http://localhost:3000

ML_MODEL_PATH=instance/ml/win_prob_model.pkl
```

3. **Khởi tạo Database, Model ML và chạy Backend bằng Production WSGI Server (`gunicorn` / `waitress`):**

```bash
cd lol-match-history
pip install gunicorn   # Trên Windows không hỗ trợ fork có thể dùng: pip install waitress

# 1. Cập nhật schema PostgreSQL & đảm bảo đã có model LightGBM
APP_ENV=prod flask --app "app:create_app('prod')" db upgrade

# 2. Terminal 1 — Chạy API bằng Gunicorn (Linux / Docker, 4 workers)
APP_ENV=prod gunicorn -w 4 -b 0.0.0.0:5000 --access-logfile - "app:create_app('prod')"
# (Hoặc nếu test chế độ prod trực tiếp trên Windows PowerShell):
# $env:APP_ENV="prod"; waitress-serve --host=0.0.0.0 --port=5000 --call app:create_app

# 3. Terminal 2 — Chạy RQ Worker xử lý hàng đợi đồng bộ "sync"
APP_ENV=prod rq worker --url redis://localhost:6379/0 sync
```

4. **Build và chạy Frontend Next.js 15 ở chế độ Production:**

```bash
cd lol-match-history/frontend

# Cấu hình .env.local trỏ tới địa chỉ Flask prod (không cần BACKEND_CLIENT_SECRET vì prod dùng Google OAuth)
# BACKEND_API_URL=http://127.0.0.1:5000

npm ci
npm run build
npm run start   # Chạy Next.js production server tại cổng 3000 (NODE_ENV=production bật cờ Secure cho HttpOnly cookie khi chạy HTTPS)
```

> **Luồng đăng nhập ở `prod`:** Truy cập giao diện Web → nhấn **"Đăng nhập Google"** trên thanh điều hướng → xác thực tài khoản Google → Backend verify ID Token + `nonce` → cấp `HttpOnly` cookie `rift_oauth_token` về trình duyệt để gọi an toàn các API qua BFF `/api/lol/*`.

### 4. Chạy Frontend Next.js 15 + BFF Proxy (`/api/lol/*`) ở chế độ Dev / DevLite

Sau khi Flask backend đã chạy ở cổng `5000`:

```bash
cd lol-match-history/frontend

# 1. Cài đặt dependencies
npm install

# 2. Tạo file .env.local (điền BACKEND_CLIENT_SECRET khớp với OAUTH_CLIENTS của backend)
cp .env.example .env.local

# 3. Chạy Next.js dev server (mặc định http://localhost:3000)
npm run dev
```

Truy cập ứng dụng tại `http://localhost:3000`.

**Biến môi trường Frontend BFF (`frontend/.env.local`, chỉ đọc ở server-side, không dùng `NEXT_PUBLIC_`):**

| Biến | Mặc định | Mô tả |
| :--- | :--- | :--- |
| `BACKEND_API_URL` | `http://127.0.0.1:5000` | Địa chỉ Flask API backend |
| `BACKEND_CLIENT_ID` | `demo-client` | OAuth `client_id` của BFF |
| `BACKEND_CLIENT_SECRET` | *(bắt buộc)* | OAuth `client_secret` giữ kín ở server-side |
| `BACKEND_OAUTH_SCOPES` | `players:read players:sync matches:read static:read` | Danh sách scope yêu cầu khi cấp JWT `RS256` |
| `BFF_ALLOWED_ORIGINS` | *(tùy chọn)* | Danh sách origin cho phép CORS (phân tách bằng dấu phẩy) |

### Các lệnh Flask CLI hỗ trợ

```bash
# Tạo dữ liệu demo (1 player + 10 trận + timeline + static catalog)
flask --app "app:create_app('devlite')" seed-demo

# Thu thập trận đấu xếp hạng thật kèm timeline từ Riot API
flask --app "app:create_app('devlite')" crawl-matches --region vn2 --target 50

# Huấn luyện mô hình LightGBM Win Probability và lưu ra instance/ml/win_prob_model.pkl
flask --app "app:create_app('devlite')" train-win-model
```

### Tài liệu API (Swagger UI)

Sau khi khởi động server, truy cập:
- Swagger UI: `http://127.0.0.1:5000/api/v1/docs/` (hoặc `http://127.0.0.1:5000/docs`)
- OpenAPI YAML: `http://127.0.0.1:5000/api/v1/openapi.yaml`

### Logging & Truy vết (`X-Trace-Id`)

Log được xuất ra `stdout` theo định dạng `%(asctime)s %(levelname)s [%(name)s] trace=%(trace_id)s %(message)s` (tự động gắn `trace_id` khớp với header `X-Trace-Id` và trường `traceId` trong lỗi RFC 9457, không ghi lộ Bearer token hay API key):

```bash
# Chạy kèm mức log chi tiết hơn và lưu đồng thời ra file instance/app.log
LOG_LEVEL=DEBUG flask --app "app:create_app('devlite')" run --debug 2>&1 | tee -a instance/app.log

# Theo dõi realtime hoặc lọc log theo traceId
tail -f instance/app.log
grep "trace=<trace_id>" instance/app.log
```

---

## Các biến môi trường chính (`.env`)

| Biến | Mặc định | Mô tả |
| :--- | :--- | :--- |
| `APP_ENV` | `devlite` | Chọn cấu hình: `devlite`, `dev`, `test`, `prod` |
| `LOG_LEVEL` | `INFO` (`WARNING` ở `test`) | Mức độ log hệ thống (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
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

## Kiểm thử (Testing)

```bash
cd lol-match-history

# Chạy toàn bộ unit & integration tests backend (90 tests)
pytest

# Kiểm tra độ phủ mã nguồn theo ngưỡng nghiệm thu (>= 85%)
pytest --cov=app/api --cov=app/services --cov-fail-under=85

# Kiểm tra TypeScript strict và production build cho Frontend Next.js 15
cd frontend
npm run typecheck
npm run build
```
