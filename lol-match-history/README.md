# RiftReview — LoL Match History & Analytics API

REST API backend (Flask 3) phục vụ tra cứu lịch sử đấu Liên Minh Huyền Thoại và phân tích hậu trận theo phong cách *Coachless Review*.

- **Phiên bản API:** `/api/v1` (OpenAPI 3.x + Swagger UI)
- **Nhóm thực hiện:** Vũ Hải Linh, Đinh Phúc Hưng (Kế hoạch Tuần 12–15 xem tại [`docs/task_assigned.md`](docs/task_assigned.md))

---

## Tính năng & Chuẩn thiết kế

- **OAuth 2.0 & JWT (`RS256` / `ES256`):** Cấp và thu hồi token (`POST /api/v1/oauth/tokens`, `POST /api/v1/oauth/revocations`), kiểm tra scope (`players:read`, `players:sync`, `matches:read`, `static:read`), object-level authorization trên `sync-jobs`, và kiểm tra `jti` bị thu hồi trên Redis.
- **Chuẩn lỗi thống nhất RFC 9457:** Mọi lỗi `4xx`/`5xx` trả về `Content-Type: application/problem+json` kèm `traceId` (và header `X-Trace-Id`).
- **Idempotency-Key (`UUIDv4`):** Chống tạo trùng job đồng bộ (`POST /api/v1/players/<puuid>/sync-jobs`), hỗ trợ replay `202` (`Idempotent-Replayed: true`), `409 Conflict` khi đang xử lý đồng thời, và `422` khi tái sử dụng key với payload khác.
- **Cursor-based (Keyset) Pagination:** Phân trang lịch sử đấu bằng cursor Base64-URL ký HMAC trên `(game_creation, match_id)`, tránh trùng/sót bản ghi khi có trận mới.
- **Chế độ chạy linh hoạt:** Hỗ trợ `DevLite` (SQLite + `fakeredis` + background thread, không cần cài Docker/Postgres/Redis) và `Dev`/`Prod` (PostgreSQL + Redis + RQ).

---

## Cấu trúc thư mục

```text
lol-match-history/
├── app/
│   ├── __init__.py          # Flask App Factory (create_app) & auto RSA keypair (Dev/Test)
│   ├── config.py            # DevConfig, DevLiteConfig, TestConfig, ProdConfig
│   ├── extensions.py        # SQLAlchemy, Flask-Migrate, Redis / FakeRedis
│   ├── models.py            # ORM Models (players, matches, match_participants, match_timelines, static_assets)
│   ├── services/            # Tầng business logic (RiotClient, sync, review, ddragon)
│   └── api/
│       ├── __init__.py      # Blueprint /api/v1 & Swagger UI
│       ├── auth.py          # Xác thực JWT RS256/ES256, scope & revocation
│       ├── docs.py          # /api/v1/openapi.yaml & /api/v1/docs
│       ├── errors.py        # RFC 9457 error handler
│       ├── health.py        # GET /api/v1/health
│       ├── idempotency.py   # Xử lý Idempotency-Key trên Redis
│       ├── oauth.py         # OAuth 2.0 client_credentials & revocation
│       ├── pagination.py    # Keyset cursor encode/decode ký HMAC
│       ├── players.py       # GET /api/v1/players/<puuid>/matches
│       └── sync_jobs.py     # POST /players/<puuid>/sync-jobs & GET /sync-jobs/<jobId>
├── docs/
│   ├── openapi.yaml         # Hợp đồng OpenAPI specification
│   └── task_assigned.md     # Phân công công việc & backlog Tuần 12–15
├── migrations/              # Alembic database migrations
├── tests/                   # Unit & integration tests (pytest)
└── pytest.ini
```

---

## Yêu cầu & Cài đặt

- Python `3.11+`
- PostgreSQL `15+` & Redis `7+` *(tùy chọn — mặc định chế độ `devlite` dùng SQLite + `fakeredis`)*

```bash
cd lol-match-history

# Tạo và kích hoạt virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Cài đặt dependencies (nếu có requirements.txt)
pip install -r requirements.txt
```

---

## Chạy ứng dụng (Local)

### 1. Chế độ `devlite` (Mặc định — không cần Postgres/Redis)

```bash
# Khởi tạo / cập nhật schema database (instance/devlite.db)
flask --app "app:create_app('devlite')" db upgrade

# Chạy Flask development server
flask --app "app:create_app('devlite')" run --debug
```

### 2. Chế độ `dev` (PostgreSQL + Redis + RQ)

Thiết lập các biến môi trường trước khi chạy:

```bash
export APP_ENV=dev
export DATABASE_URL="postgresql+psycopg://user:password@localhost:5432/lol_match_history"
export REDIS_URL="redis://localhost:6379/0"
export SECRET_KEY="your-secret-key"
export RIOT_API_KEY="RGAPI-..."

flask --app app:create_app db upgrade
flask --app app:create_app run --debug
```

### Tài liệu API (Swagger UI)

Sau khi khởi động server, truy cập:
- Swagger UI: `http://127.0.0.1:5000/api/v1/docs/` (hoặc `http://127.0.0.1:5000/docs`)
- OpenAPI YAML: `http://127.0.0.1:5000/api/v1/openapi.yaml`

---

## Các biến môi trường chính

| Biến | Mặc định | Mô tả |
| :--- | :--- | :--- |
| `APP_ENV` | `devlite` | Chọn cấu hình: `devlite`, `dev`, `test`, `prod` |
| `DATABASE_URL` | `sqlite:///instance/devlite.db` | Chuỗi kết nối SQLAlchemy |
| `REDIS_URL` | `redis://localhost:6379/0` | Chuỗi kết nối Redis |
| `USE_FAKE_REDIS` | `false` (`true` ở `devlite`/`test`) | Dùng `fakeredis` thay cho Redis server |
| `SECRET_KEY` | *(bắt buộc trong `.env`)* | Khóa ký HMAC cho cursor pagination (copy từ `.env.example`) |
| `RIOT_API_KEY` | `""` | Riot Games API Key (giữ ở backend, không lộ ra client) |
| `ENABLE_DEV_OAUTH` | `true` (`false` ở `prod`) | Bật endpoint cấp JWT nội bộ `/api/v1/oauth/tokens` |
| `SYNC_COOLDOWN_SEC` | `120` | Thời gian chờ giữa 2 lần đồng bộ của cùng 1 `puuid` (giây) |

---

## Danh sách Endpoint (`/api/v1`)

| Method & Path | Scope | Mô tả |
| :--- | :--- | :--- |
| `GET /api/v1/health` | Public | Kiểm tra trạng thái Flask app, DB và Redis |
| `POST /api/v1/oauth/tokens` | Client Creds | Cấp JWT `RS256` (`grant_type=client_credentials`) |
| `POST /api/v1/oauth/revocations` | Client Creds | Thu hồi JWT theo `jti` (RFC 7009) |
| `POST /api/v1/players/<puuid>/sync-jobs` | `players:sync` | Tạo job đồng bộ bất đồng bộ (hỗ trợ `Idempotency-Key` & cooldown 120s) |
| `GET /api/v1/sync-jobs/<jobId>` | `players:sync` | Kiểm tra trạng thái job đồng bộ (`createdBy == sub`) |
| `GET /api/v1/players/<puuid>/matches` | `matches:read` | Danh sách lịch sử đấu phân trang cursor + lọc `queueId`, `championId` + `summary` |
| `GET /api/v1/regions/<region>/players/<gameName>/<tagLine>` | `players:read` | Tra cứu hồ sơ Riot ID *(theo hợp đồng `openapi.yaml`)* |
| `GET /api/v1/matches/<matchId>/review` | `matches:read` | Phân tích hậu trận, timeline & LightGBM *(theo hợp đồng `openapi.yaml`)* |
| `GET /api/v1/static-catalogs/<patch>` | `static:read` | Danh mục tướng/trang bị/ngọc từ Data Dragon *(theo hợp đồng `openapi.yaml`)* |

**Demo OAuth Clients (Dev/Test):**
- `demo-client` / `demo-secret` (full scopes)
- `other-client` / `other-secret` (full scopes, dùng test BOLA/ownership)
- `readonly-client` / `readonly-secret` (chỉ có `matches:read`)

---

## Kiểm thử (Testing)

```bash
cd lol-match-history
pytest
```

Kiểm tra độ phủ mã nguồn:

```bash
pytest --cov=app --cov-report=term-missing
```
