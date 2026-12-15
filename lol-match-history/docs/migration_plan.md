# Kế Hoạch Chuyển Đổi & Nâng Cấp Hệ Thống (Migration Plan) — RiftReview

> **Phạm vi tài liệu:** Tài liệu này mô tả đầy đủ 4 trụ cột chuyển đổi (*Migration*) của hệ thống **RiftReview API & Web**:
> 1. **API Versioning & Deprecation Migration** (`/api/v1` → `/api/v2`, chuyển đổi xác thực Dev → Production).
> 2. **Database Schema Migration** (quản trị lược đồ bằng Alembic từ SQLite `DevLite` tới PostgreSQL 15).
> 3. **Infrastructure & Data Migration** (từ môi trường `DevLite` cục bộ sang `Docker Compose` / `Production` gồm PostgreSQL 15 + Redis 7 + RQ Worker + Gunicorn + Next.js 15).
> 4. **ML Model Artifact Migration** (chuyển đổi thực tế từ `pickle` sang định dạng văn bản an toàn `lgbm_json_v1` + chữ ký HMAC-SHA256 `.sig`).

---

## 1. API Versioning, Breaking-Change & Deprecation Migration (`/api/v1` → `/api/v2`)

### 1.1. Phân loại Thay đổi Hợp đồng API
Hệ thống áp dụng **URI Path Versioning** bắt buộc với tiền tố `/api/v1/...` (được kiểm chứng tự động qua `tests/unit/test_openapi_spec.py` đối chiếu `docs/openapi.yaml`).

| Loại thay đổi | Ví dụ cụ thể trong RiftReview | Chính sách Version |
| :--- | :--- | :--- |
| **Non-breaking (Tương thích ngược)** | • Thêm trường tùy chọn mới vào response (VD: `analytics.laneMatchups`, `analytics.playerContributions`, `modelMetrics`).<br>• Thêm endpoint mới (VD: `GET /metrics`, `POST /oauth/google/exchange`).<br>• Thêm query parameter tùy chọn hoặc header quan sát (`X-Trace-Id`, `X-RateLimit-*`). | **Giữ nguyên `/api/v1`**, cập nhật `docs/openapi.yaml` và chạy `test_openapi_spec.py`. |
| **Breaking Change (Phá vỡ tương thích)** | • Đổi tên/xóa trường đang dùng hoặc đổi kiểu dữ liệu trong response schema.<br>• Thay đổi cấu trúc con trỏ phân trang hoặc hành vi bắt buộc của query/body.<br>• Thay đổi cơ chế xác thực bắt buộc hoặc thu hẹp scope hiện có. | **Bắt buộc nâng major version lên `/api/v2`** và chạy song song với `/api/v1` trong thời gian chuyển đổi. |

### 1.2. Lộ trình Chuyển đổi 4 Giai đoạn (*Expand–Contract / Parallel-Run*)

```mermaid
flowchart LR
    P1["Phase 1: Dual-Run<br/>Mở song song /api/v1 & /api/v2<br/>Cập nhật OpenAPI + Changelog"] --> P2["Phase 2: Deprecation Notice<br/>Gắn Deprecation & Sunset (RFC 8594)<br/>Theo dõi lưu lượng qua Prometheus"]
    P2 --> P3["Phase 3: Client Cutover<br/>Chuyển Next.js BFF (/api/lol/*)<br/>& API consumers sang /api/v2"]
    P3 --> P4["Phase 4: Sunset & Decommission<br/>Lưu lượng v1 -> 0%<br/>Trả 410 Gone (RFC 9457)"]
```

1. **Phase 1 — Dual-Run (Tối thiểu 30 ngày):**
   - Đăng ký blueprint mới `api_v2` (`/api/v2`) song song với `api_v1` (`/api/v1`), dùng chung tầng `app/services/` và `app/ml/` để tránh nhân đôi logic nghiệp vụ.
   - Phát hành tài liệu đặc tả mới và hướng dẫn chuyển đổi từng field cho client.
2. **Phase 2 — Deprecation & Telemetry Monitoring:**
   - Gắn 3 header tiêu chuẩn lên mọi response của `/api/v1/*`:
     ```http
     Deprecation: true
     Sunset: Wed, 31 Mar 2027 23:59:59 GMT
     Link: </api/v2/docs>; rel="successor-version"
     ```
   - Giám sát tỉ lệ traffic còn gọi `/api/v1` bằng **Prometheus** (`GET /metrics`):
     ```promql
     sum by (url_rule) (rate(riftreview_http_request_duration_seconds_count{url_rule=~"/api/v1/.*"}[5m]))
     ```
   - Truy vết client/subject chưa nâng cấp thông qua bảng `app_logs` (cột `path`, `subject`, `trace_id`).
3. **Phase 3 — Transparent Client Cutover qua Next.js BFF Proxy:**
   - Do Web UI không gọi trực tiếp Flask mà đi qua lớp trung gian **Next.js BFF Proxy** (`frontend/src/app/api/lol/[...path]/route.ts`), nhóm chỉ cần cập nhật bộ ánh xạ đường dẫn/DTO tại BFF từ `/api/v1/...` → `/api/v2/...` mà **không gây gián đoạn người dùng trình duyệt**.
4. **Phase 4 — Sunset & Decommission:**
   - Khi lưu lượng `/api/v1` giảm về ngưỡng an toàn (`< 0.1%` hoặc quá ngày `Sunset`), trả mã **`410 Gone`** chuẩn **RFC 9457** (`application/problem+json`) kèm `code: "API_VERSION_SUNSET"` và đường dẫn tới `/api/v2/docs`.

### 1.3. Chuyển đổi Cơ chế Xác thực Thực tế (`Dev OAuth` → `Production Google OIDC`)
Dự án đã thiết kế sẵn đường chuyển đổi an toàn không phụ thuộc mã nguồn rẽ nhánh:
- **Giai đoạn Dev / DevLite:** Bật `ENABLE_DEV_OAUTH=true` (`POST /api/v1/oauth/tokens` cấp JWT RS256); Next.js BFF tự động fallback sang `bff-auth.ts` khi chưa có cookie Google.
- **Giai đoạn Production (`APP_ENV=prod`):**
  1. `ProdConfig` cố định `ENABLE_DEV_OAUTH=False` và `validate_config()` **fail-fast** (`RuntimeError`) nếu phát hiện cấu hình bật nhầm Dev OAuth ở Prod.
  2. Endpoint `/api/v1/oauth/tokens` trả **`404 OAUTH_ENDPOINT_DISABLED`**; `bff-auth.ts` tự động ngừng fallback và trả `401 GOOGLE_OAUTH_REQUIRED`.
  3. Toàn bộ người dùng chuyển sang luồng **Google OIDC Authorization Code + One-Time Ticket Exchange** (`POST /api/v1/oauth/google/exchange`) xác thực chữ ký bằng Google JWKS.

---

## 2. Database Schema Migration Plan (Alembic)

### 2.1. Lịch sử Lược đồ Hiện tại (`migrations/versions/`)
Toàn bộ thay đổi CSDL đều được quản lý bằng **Flask-Migrate / Alembic** và sử dụng kiểu thích ứng `sa.JSON().with_variant(postgresql.JSONB(), 'postgresql')` để chạy đồng nhất trên cả SQLite (`DevLite`) lẫn PostgreSQL 15 (`Docker`/`Prod`):

| Revision ID | Parent | Nội dung thay đổi | Khả năng Rollback |
| :--- | :--- | :--- | :---: |
| `f7721fed3503` | *(root)* | Khởi tạo 5 bảng lõi: `matches`, `players` (`idx_players_riotid`), `static_assets`, `match_participants`, `match_timelines`. | Có (`downgrade()` drop 5 bảng) |
| `a3b8c9d1e2f4` | `f7721fed3503` | Thêm bảng `app_logs` (khóa chính `Integer`/`BigInteger` theo dialect) + 3 index (`idx_app_logs_created_at`, `idx_app_logs_level_created`, `idx_app_logs_trace_id`). | Có (`downgrade()` drop index & bảng) |

### 2.2. Quy tắc Schema Migration Không Gián Đoạn (*Zero-Downtime Expand–Contract*)
Đối với các thay đổi CSDL trong tương lai trên PostgreSQL Production:
1. **Không bao giờ đổi tên/xóa cột trực tiếp trong 1 lần deploy:**
   - *Bước Expand:* Thêm cột mới dạng `NULLABLE` (hoặc có `server_default`), deploy code ghi song song cả cột cũ và cột mới.
   - *Bước Backfill:* Chạy batch script điền dữ liệu quá khứ vào cột mới (chia nhỏ từng lô `500–1.000` bản ghi để không khóa bảng).
   - *Bước Contract:* Deploy code chỉ đọc/ghi cột mới, sau đó mới tạo revision Alembic xóa cột cũ ở đợt phát hành tiếp theo.
2. **Tạo Index an toàn:** Với bảng lớn (`match_participants`, `app_logs`), ưu tiên tạo index với `postgresql_concurrently=True` ngoài transaction block để không chặn ghi.
3. **Cơ chế tự động khi triển khai Docker:** `docker-entrypoint.sh` tự chạy `flask --app "app:create_app()" db upgrade` **trước khi Gunicorn lắng nghe cổng `5000`**, còn container `worker` đặt `RUN_MIGRATIONS=false` và đợi `api` đạt trạng thái `healthy` để tránh 2 tiến trình cùng chạy migration song song (*migration race condition*).

### 2.3. Quy trình Chạy & Rollback Database Migration

```bash
# 1. Sao lưu bắt buộc trước khi migrate trên PostgreSQL Production
docker exec riftreview-postgres pg_dump -U riftreview -Fc riftreview > backup_pre_migration_$(date +%Y%m%d_%H%M).dump

# 2. Kiểm tra revision hiện tại & áp dụng migration mới nhất
flask --app "app:create_app()" db current
flask --app "app:create_app()" db upgrade

# 3. Kiểm tra toàn vẹn sau khi migrate
curl -fsS http://127.0.0.1:5000/api/v1/health

# 4. Rollback khẩn cấp nếu phát hiện lỗi schema sau khi nâng cấp
flask --app "app:create_app()" db downgrade f7721fed3503
# Hoặc khôi phục toàn bộ snapshot nếu đã thay đổi dữ liệu:
# docker exec -i riftreview-postgres pg_restore -U riftreview -d riftreview --clean --if-exists < backup_pre_migration.dump
```

---

## 3. Infrastructure & Data Migration (`DevLite` → `Docker Compose` / `Production`)

### 3.1. Ma trận Đối chiếu Môi trường

| Thành phần | `DevLite` (Local / Backup Offline) | `Docker Compose` (`dev`) | `Production` (`prod`) |
| :--- | :--- | :--- | :--- |
| **Database** | SQLite (`instance/devlite.db`) | PostgreSQL 15 (`postgres:15-alpine`, volume `postgres_data`) | Managed PostgreSQL 15+ (SSL + backup tự động) |
| **Cache & Broker** | `FakeRedis` (in-memory) | Redis 7 (`redis:7-alpine`, AOF persistence) | Managed Redis 7+ (TLS + auth) |
| **Async Sync** | `SYNC_MODE=thread` | `SYNC_MODE=rq` + container `riftreview-worker` (`queue: sync`) | `SYNC_MODE=rq` + nhiều RQ Worker replicas |
| **WSGI Server** | Flask dev server | Gunicorn (`--workers 1 --threads 8`) | Gunicorn / Reverse Proxy (Nginx + HTTPS TLS) |
| **Auth** | Dev OAuth `client_credentials` + BFF fallback | Dev OAuth hoặc Google OIDC | **Bắt buộc Google OIDC / JWKS** (`ENABLE_DEV_OAUTH=false`) |
| **DB Logging** | `LOG_DB_LEVEL=INFO` | `LOG_DB_LEVEL=INFO` | `LOG_DB_LEVEL=WARNING` + cron `flask prune-logs --days 30` |

### 3.2. Quy trình Chuyển đổi từng bước (Cutover Runbook)

1. **Bước 1 — Pre-flight Check (Chuẩn bị cấu hình):**
   - Khởi tạo `.env` từ `.env.example`, sinh `SECRET_KEY` mạnh (`>= 32` ký tự ngẫu nhiên), điền `RIOT_API_KEY` (hoặc cấu hình Google OAuth nếu chạy `prod`).
   - Kiểm tra hợp lệ file orchestration: `docker compose config --quiet`.
2. **Bước 2 — Dựng Hạ tầng & Tự động Migrate Schema:**
   ```bash
   cd lol-match-history
   docker compose up --build -d
   docker compose ps
   ```
   - Kết quả đo thực tế: Cold build + kéo image + migrate + seed + khởi động toàn bộ 5 container (`postgres`, `redis`, `api`, `worker`, `frontend`) mất **`146.8 giây` (< 3 phút)**.
3. **Bước 3 — Chuyển dữ liệu (Data Migration Options):**
   - *Phương án A (Dữ liệu demo tức thì):* Mặc định `SEED_DEMO_ON_START=true` tự tạo `Player1#VN2` + 10 trận + timelines + static catalog idempotent.
   - *Phương án B (Dữ liệu xếp hạng thật mới nhất):* Đặt `SEED_DEMO_ON_START=false`, chạy `docker compose exec api flask --app "app:create_app()" crawl-matches --region vn2 --target 200` hoặc gọi API `POST /api/v1/players/{puuid}/sync-jobs` để RQ Worker tự kéo và chuẩn hóa vào PostgreSQL.
   - *Phương án C (Di chuyển nguyên trạng `222` trận từ `instance/devlite.db` sang PostgreSQL):* Xuất các bảng theo đúng thứ tự khóa ngoại (`players` → `matches` → `match_participants` → `match_timelines` → `static_assets`) bằng script SQLAlchemy `session.merge()` để đảm bảo idempotent không trùng khóa chính.
4. **Bước 4 — Post-Cutover Verification Gates (Tiêu chí xác nhận thành công):**
   - [ ] `GET /api/v1/health` trả `200 OK` với `database: "up"`, `redis: "up"`, `syncMode: "rq"`.
   - [ ] `GET /metrics` trả `200 OK` chứa đủ Prometheus RED metrics (`riftreview_http_request_duration_seconds_*`).
   - [ ] `GET /api/lol/matches/<matchId>/review` qua Frontend BFF trả `200 OK`, `"modelSource": "lightgbm"`, đủ `10` `playerContributions` và `5` `laneMatchups`.
   - [ ] `docker compose logs worker` hiển thị `*** Listening on sync...`.
   - [ ] Chạy `pytest --cov=app --cov-fail-under=85` đạt `117/117 PASS` (`92.91%` coverage) và Locust load test đạt SLO (`error_rate < 1%`, `p95 < 300ms`).

### 3.3. Phương án Rollback & Dự phòng Offline (`< 30 giây`)
Nếu Docker daemon, mạng internet hoặc `RIOT_API_KEY` gặp sự cố đột xuất:
```powershell
# Dừng stack Docker (giải phóng cổng 5000 & 3000)
cd lol-match-history
docker compose down

# Chuyển tức thì về chế độ DevLite offline (dùng sẵn 222 trận thật & 1.215 người chơi trong instance/devlite.db)
flask --app "app:create_app('devlite')" run --host 127.0.0.1 --port 5000
# (Hoặc khôi phục nhanh dữ liệu mẫu bằng: flask --app "app:create_app('devlite')" seed-demo)
```

---

## 4. ML Artifact Migration Plan (Legacy `pickle` → Safe `lgbm_json_v1` + HMAC `.sig`)

Đây là đợt nâng cấp bảo mật **đã thực thi thực tế** giữa PR `#5` và PR `#6` nhằm xử lý triệt để rủi ro **Remote Code Execution (RCE)** của `pickle.load()` và chi phí đọc đĩa lặp lại ở mỗi request `/review`:

| Tiêu chí | Định dạng cũ (Legacy `pickle`) | Định dạng mới (`lgbm_json_v1` + `.sig`) |
| :--- | :--- | :--- |
| **Định dạng lưu trữ** | Binary Python `pickle` | Văn bản UTF-8 JSON (`booster_.model_to_string()` + `stats_store` + `metrics`) |
| **Toàn vẹn & Chống sửa đổi** | Không có | File chữ ký kèm theo `.sig` dùng **HMAC-SHA256** với `SECRET_KEY` |
| **Hiệu năng nạp** | Đọc ổ đĩa ở mỗi request | Cache trong RAM `app.extensions["ml_model_cache"]` theo `(path, mtime_ns)` |
| **Đóng gói đa môi trường** | Gặp rủi ro khác phiên bản Python/sklearn | Độc lập phiên bản Python; bản đóng gói `app/ml/artifacts/win_prob_model.pkl` (`168 KB`, **`AUC = 0.8898`**, **`LogLoss = 0.416`**) chạy ngay trong Docker & mọi máy |

### Quy trình Chuyển đổi An toàn (*Graceful Degradation*)
1. **Không làm sập API khi gặp file cũ:** Trong `app/ml/model.py`, `load_win_model()` kiểm tra định dạng JSON `lgbm_json_v1` và chữ ký `.sig` (nếu tồn tại). Nếu gặp file `pickle` cũ hoặc file bị chỉnh sửa sai chữ ký, hàm ghi log `WARNING` và trả `None` để API `/review` **tự động hạ cấp mượt về công thức `heuristic`** (`200 OK`, không bao giờ trả `500`).
2. **Tái xuất artifact an toàn:**
   ```bash
   flask --app "app:create_app('devlite')" train-win-model --min-matches 100
   # Xuất instance/ml/win_prob_model.pkl (lgbm_json_v1) + instance/ml/win_prob_model.pkl.sig
   # Cập nhật bản bundled (không commit .sig dùng SECRET_KEY cục bộ):
   cp instance/ml/win_prob_model.pkl app/ml/artifacts/win_prob_model.pkl
   ```
3. **Kiểm chứng sau nâng cấp:** Xác nhận `GET /api/v1/matches/<matchId>/review` trả `"modelSource": "lightgbm"` và vượt qua bài kiểm thử chống giả mạo chữ ký trong `tests/integration/test_security_hardening.py`.

---

## 5. Ma trận Rủi ro Chuyển đổi & Biện pháp Kiểm soát

| Rủi ro khi Migration | Mức ảnh hưởng | Biện pháp phòng ngừa & Xử lý |
| :--- | :---: | :--- |
| **Race condition khi 2 container cùng chạy `db upgrade`** | Cao | Chỉ `api` đặt `RUN_MIGRATIONS=true`; `worker` đặt `RUN_MIGRATIONS=false` và `depends_on: api (service_healthy)`. |
| **Sai chữ ký `.sig` do khác `SECRET_KEY` giữa các máy** | Trung bình | Bản bundled `app/ml/artifacts/win_prob_model.pkl` không kèm `.sig` cục bộ; file `.sig` chỉ sinh tự động tại `instance/ml/` theo `SECRET_KEY` của từng môi trường. |
| **Rate limit chặn nhầm kịch bản Load Test (Locust)** | Thấp | Hỗ trợ biến môi trường `RATE_LIMIT_ENABLED` trong `docker-compose.yml` để bật/tắt linh hoạt khi đo hiệu năng trên staging, luôn bật `true` ở Production. |
| **Hết hạn `RIOT_API_KEY` (24h) hoặc mất mạng khi vận hành/demo** | Trung bình | Luôn có sẵn `SEED_DEMO_ON_START=true` trên Docker và phương án fallback `DevLite` offline (`222` trận thật + `1.215` players + LightGBM bundled). |
| **Bật nhầm `ENABLE_DEV_OAUTH=true` khi chuyển lên Production** | Cao | `ProdConfig` khóa cứng `ENABLE_DEV_OAUTH=False` và `validate_config()` chặn khởi động ngay (`fail-fast`). |
