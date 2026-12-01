# RiftReview — LoL Match History & Analytics API

REST API backend (Flask 3 + SQLAlchemy 2 + Redis + LightGBM) phục vụ tra cứu lịch sử đấu Liên Minh Huyền Thoại và phân tích hậu trận theo phong cách *Coachless Review*.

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
- **Chế độ chạy linh hoạt:** Hỗ trợ `DevLite` (SQLite + `fakeredis` + background thread, không cần cài Docker/Postgres/Redis) và `Dev`/`Prod` (PostgreSQL + Redis + RQ).

---

## Cấu trúc thư mục

```text
lol-match-history/
├── app/
│   ├── __init__.py          # Flask App Factory (create_app) & auto RSA keypair (Dev/Test)
│   ├── cli.py               # CLI: seed-demo, crawl-matches, train-win-model
│   ├── config.py            # DevConfig, DevLiteConfig, TestConfig, ProdConfig (nạp .env)
│   ├── extensions.py        # SQLAlchemy, Flask-Migrate, Redis / FakeRedis
│   ├── models.py            # ORM Models (players, matches, match_participants, match_timelines, static_assets)
│   ├── api/
│   │   ├── __init__.py      # Blueprint /api/v1 & Swagger UI
│   │   ├── auth.py          # Xác thực JWT RS256/ES256, scope & Redis jti revocation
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
├── migrations/              # Alembic database migrations
├── tests/
│   ├── integration/         # Kiểm thử bảo mật, RFC 9457, OAuth, Idempotency, Cursor
│   └── unit/                # Kiểm thử services, RiotClient, DDragon, ML, /review, CLI
├── .env.example             # File mẫu biến môi trường
├── requirements.txt
└── pytest.ini
```

---

## Yêu cầu & Cài đặt

- Python `3.11+`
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

Cấu hình `APP_ENV=dev`, `DATABASE_URL`, `REDIS_URL`, `SECRET_KEY`, `OAUTH_CLIENTS`, `RIOT_API_KEY` trong `.env`, sau đó chạy:

```bash
flask --app app:create_app db upgrade
flask --app app:create_app run --debug
```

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

---

## Các biến môi trường chính (`.env`)

| Biến | Mặc định | Mô tả |
| :--- | :--- | :--- |
| `APP_ENV` | `devlite` | Chọn cấu hình: `devlite`, `dev`, `test`, `prod` |
| `SECRET_KEY` | *(bắt buộc trong `.env`)* | Khóa ký HMAC cho cursor pagination (không commit lên Git) |
| `OAUTH_CLIENTS` | `{}` | Chuỗi JSON ánh xạ `client_id` → `{secret, scopes}` (xem `.env.example`) |
| `DATABASE_URL` | `sqlite:///instance/devlite.db` | Chuỗi kết nối SQLAlchemy |
| `REDIS_URL` | `redis://localhost:6379/0` | Chuỗi kết nối Redis |
| `USE_FAKE_REDIS` | `false` (`true` ở `devlite`/`test`) | Dùng `fakeredis` thay cho Redis server |
| `RIOT_API_KEY` | `""` | Riot Games API Key (giữ ở backend, không lộ ra client) |
| `ENABLE_DEV_OAUTH` | `true` (`false` ở `prod`) | Bật endpoint cấp/thu hồi JWT nội bộ `/api/v1/oauth/*` |
| `SYNC_COOLDOWN_SEC` | `120` | Thời gian chờ giữa 2 lần đồng bộ của cùng 1 `puuid` (giây) |
| `ML_MODEL_PATH` | `instance/ml/win_prob_model.pkl` | Đường dẫn file mô hình LightGBM đã huấn luyện |

---

## Danh sách Endpoint (`/api/v1`)

| Method & Path | Scope | Mô tả |
| :--- | :--- | :--- |
| `GET /api/v1/health` | Public | Kiểm tra trạng thái Flask app, DB và Redis |
| `POST /api/v1/oauth/tokens` | Client Creds | Cấp JWT `RS256` (`grant_type=client_credentials`, chỉ nhận `application/json`) |
| `POST /api/v1/oauth/revocations` | Client Creds | Thu hồi JWT theo `jti` (RFC 7009, chỉ nhận `application/json`) |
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

# Chạy toàn bộ unit & integration tests (34 tests)
pytest

# Kiểm tra độ phủ mã nguồn theo ngưỡng nghiệm thu (>= 85%)
pytest --cov=app/api --cov=app/services --cov-fail-under=85
```
