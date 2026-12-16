# Báo cáo Kiểm thử Tự động, Đánh giá Hiệu năng & Security Review — RiftReview API

---

## 1. Automated Testing và Đánh giá Hiệu năng

### 1.1 Kết quả Test Suite & Độ phủ Mã nguồn (Code Coverage)

Chạy toàn bộ bộ test tự động bằng lệnh:
```bash
cd lol-match-history
.venv/bin/pytest --cov=app --cov-report=term-missing -q
```

- **Tổng số test:** **116 tests** (`116 passed`, `0 failed`, `0 skipped`) — thời gian thực thi **11.05 giây** (gồm 40 Functional/Unit tests và 76 Integration/Contract tests; đã bổ sung test bảo mật hardening, Prometheus RED metrics + Alert Rules, OpenTelemetry tracing và tự động xóa log sau 7 ngày).
- **Tổng độ phủ toàn hệ thống (`app/`):** **93%** (`3,164` statements, `209` missed) — vượt xa ngưỡng nghiệm thu `>= 85%`.

| Phân nhóm Test | File | Số test | Trạng thái |
| :--- | :--- | :---: | :---: |
| Integration — Edge Cases & Bounds | `tests/integration/test_edge_cases.py` | 56 | PASS |
| Integration — Security, Auth & RFC 9457 | `tests/integration/test_security_errors.py` | 9 | PASS |
| Integration — Google OAuth / OIDC | `tests/integration/test_google_oauth.py` | 6 | PASS |
| Integration — Security Hardening | `tests/integration/test_security_hardening.py` | 5 | PASS |
| Unit — Match Review API | `tests/unit/test_match_review_api.py` | 6 | PASS |
| Unit — Riot HTTP Client & Rate Limit | `tests/unit/test_riot_client.py` | 5 | PASS |
| Unit — OpenAPI 3.0.3 & Schema Contract | `tests/unit/test_openapi_spec.py` | 4 | PASS |
| Unit — Sync & Timeline Services | `tests/unit/test_sync_and_timeline_service.py` | 4 | PASS |
| Unit — OpenTelemetry Tracing | `tests/unit/test_tracing.py` | 3 | PASS |
| Unit — Alerts & 7-Day Log Retention | `tests/unit/test_alerts_and_log_retention.py` | 3 | PASS |
| Unit — Data Dragon Service | `tests/unit/test_ddragon_service.py` | 3 | PASS |
| Unit — ML Pipeline (LightGBM / WPA%) | `tests/unit/test_ml_pipeline.py` | 3 | PASS |
| Unit — Prometheus RED Metrics | `tests/unit/test_metrics.py` | 2 | PASS |
| Unit — Crawler / Player / Logging / CLI | `test_crawler_service.py`, `test_player_service.py`, `test_logging.py`, `test_cli_seed_demo.py` | 7 | PASS |
| **Tổng cộng** | **17 files** | **116** | **100% PASS** |

#### Độ phủ mã nguồn theo tầng (`pytest-cov`)

| Tầng / Module tiêu biểu | Statements | Missed | Coverage |
| :--- | :---: | :---: | :---: |
| `app/models.py`, `app/api/players.py`, `app/logging_config.py`, `app/constants.py`, `app/exceptions.py` | 216 | 0 | **100%** |
| `app/__init__.py` | 76 | 1 | **99%** |
| `app/api/sync_jobs.py`, `app/services/player_service.py`, `app/services/timeline_service.py` | 315 | 9 | **97%** |
| `app/api/oauth.py`, `app/api/matches.py`, `app/api/errors.py`, `app/config.py`, `app/services/riot_client.py` | 701 | 29 | **96%** |
| `app/metrics.py`, `app/api/idempotency.py`, `app/api/docs.py`, `app/ml/stats_store.py` | 243 | 12 | **95%** |
| `app/api/common.py`, `app/api/static_catalogs.py` | 179 | 13 | **93%** |
| `app/ml/model.py`, `app/services/ddragon_service.py`, `app/ml/features.py`, `app/cli.py` | 857 | 71 | **91–92%** |
| `app/api/auth.py`, `app/services/crawler_service.py`, `app/api/rate_limit.py`, `app/services/sync_service.py`, `app/tracing.py` | 508 | 66 | **84–88%** |
| **Toàn bộ `app/`** | **3,164** | **209** | **93%** |

#### Phân tích phần chưa được kiểm thử (Coverage Gaps)
1. **`app/tracing.py` (84% — 5 dòng missed) & `app/api/rate_limit.py` (86% — 6 dòng missed):** Nhánh cấu hình `OTLP` HTTP exporter thực tế tới Jaeger/Tempo (`OTEL_EXPORTER_OTLP_ENDPOINT`) và nhánh `X-Forwarded-For` / fail-open khi Redis rate limiter mất kết nối.
2. **`app/services/sync_service.py` (86% — 23 dòng missed) & `app/services/crawler_service.py` (88% — 13 dòng missed):** Chế độ chạy nền bằng **RQ worker thật** (`SYNC_MODE=rq`, kết nối Redis thật) và nhánh lỗi mạng khi crawl snowball BFS nhiều vòng; bộ test hiện chạy ở `SYNC_MODE=inline` với `fakeredis`.
3. **`app/api/auth.py` (88% — 19 dòng missed):** Nhánh lỗi mạng khi `GOOGLE_JWKS_URL` không phản hồi (`503 JWKS_UNAVAILABLE`), cơ chế tự refresh cache JWKS khi Google xoay vòng `kid`, và nhánh xác thực IdP ngoài không phải Google qua `JWT_JWKS_URL`.
4. **`app/cli.py` (91% — 13 dòng missed):** Lệnh `clear-demo` (dòng 496–525) chưa có unit test riêng.
5. **Frontend & E2E thực tế:** Frontend Next.js 15 hiện kiểm tra bằng `npm run typecheck` và `npm run build`, chưa có bộ E2E trình duyệt (Playwright/Cypress) test tương tác UI + BFF Proxy thực tế với PostgreSQL + Redis thật.

---

### 1.2 Thực nghiệm Performance / Load Testing (Locust)

File kịch bản tải được xây dựng tại [`tests/load/locustfile.py`](../tests/load/locustfile.py).

#### Điều kiện thực nghiệm
- **Môi trường:** Linux local, Python `3.14.4`, Flask 3 dev server (`--no-reload`, chế độ `devlite`: SQLite `/tmp/rift_loadtest.db` + `fakeredis`, `LOG_TO_DB=false`), dữ liệu seed từ `flask seed-demo` (1 player, 10 matches, 100 participants, 10 timelines, 2 static catalogs).
- **Công cụ:** Locust `2.47.0` (`--headless`).
- **Tải & Thời lượng:** **30 concurrent users**, tốc độ tăng tải (`spawn rate`) **5 users/giây**, thời lượng **20 giây**, thời gian nghỉ giữa các request `0.1–0.4s`.
- **Workload hỗn hợp (Weighted Tasks):**
  - `on_start`: Cấp JWT RS256 (`POST /oauth/tokens`), lấy `matchId` và `ETag`.
  - `@task(4)`: `GET /api/v1/players/:puuid/matches?limit=10` (33%)
  - `@task(3)`: `GET /api/v1/regions/:region/players/:riotId` (25%)
  - `@task(2)`: `GET /api/v1/matches/:matchId/review?focusPuuid=:puuid` (17%)
  - `@task(2)`: `GET /api/v1/static-catalogs/latest` kèm `If-None-Match` → `304` (17%)
  - `@task(1)`: `GET /api/v1/health` (8%)

#### Kết quả đo đạc (Latency p50/p95, Throughput, Error Rate)

| Endpoint | Reqs | Fails (Error Rate) | Avg (ms) | p50 (ms) | p95 (ms) | Max (ms) | Throughput (req/s) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `GET /api/v1/health` | 47 | 0 (0.00%) | 19 | 5 | 140 | 178 | 7.00 |
| `GET /api/v1/regions/:region/players/:riotId` | 98 | 0 (0.00%) | 20 | 5 | 140 | 166 | 14.60 |
| `GET /api/v1/static-catalogs/latest` | 30 | 0 (0.00%) | 14 | 11 | 35 | 52 | 4.47 |
| `GET /api/v1/static-catalogs/latest (304 ETag)` | 77 | 0 (0.00%) | 30 | 10 | 140 | 179 | 11.47 |
| `GET /api/v1/matches/:matchId/review` | 76 | 0 (0.00%) | 37 | 22 | 190 | 221 | 11.32 |
| `GET /api/v1/players/:puuid/matches` | 152 | 0 (0.00%) | 82 | 34 | **320** | **425** | 22.64 |
| `POST /api/v1/oauth/tokens` | 30 | 0 (0.00%) | 133 | 150 | 190 | 187 | 4.47 |
| **Aggregated (Toàn hệ thống)** | **510** | **0 (0.00%)** | **49** | **15** | **200** | **425** | **75.96 req/s** |

- **Đánh giá nhanh:** Với 30 người dùng đồng thời trên 1 process Flask đơn luồng, hệ thống đạt **75.96 req/s**, **0.00% lỗi**, **p50 = 15 ms** và **p95 = 200 ms**.

#### Nhận diện vấn đề hiệu năng & Giải pháp cải tiến

1. **Vấn đề 1 (Nổi bật nhất): Tail latency cao trên `GET /players/:puuid/matches` (`p95 = 320 ms`, `max = 425 ms`)**
   - *Nguyên nhân:* Mỗi request thực hiện 4 truy vấn SQL nối tiếp (`Player` → `summary_stmt` quét toàn bộ trận khớp bộ lọc → truy vấn trang cursor → truy vấn toàn bộ 10 `MatchParticipant` của từng trận), đồng thời chịu nghẽn GIL trên 1 process Flask dev server.
   - *Giải pháp:* Cache kết quả `summary` theo `(puuid, queueId, championId)` trên Redis (TTL 5 phút, xóa cache khi `sync-job` hoàn tất); triển khai Production bằng **Gunicorn nhiều worker** (`-w 4`) + PostgreSQL connection pooling.

2. **Vấn đề 2: Tái nạp model `.pkl` & tính toán lặp lại trên `GET /matches/:matchId/review` (`p95 = 190 ms`)**
   - *Nguyên nhân:* `load_win_model()` trong `app/ml/model.py` gọi `pickle.load()` từ ổ đĩa và `analyze_match_review()` suy luận lại toàn bộ timeline + WPA% ở **mọi request**, dù trận đấu đã kết thúc (dữ liệu bất biến).
   - *Giải pháp:* Cache object model trong bộ nhớ (`functools.lru_cache` / `app.extensions`) khi khởi động app, và cache kết quả JSON của `analytics` trên Redis theo `(matchId, focusTeamId)` với TTL dài (24h).

3. **Vấn đề 3: Ghi log đồng bộ vào DB (`LOG_TO_DB=true`)**
   - *Nguyên nhân:* `DatabaseLogHandler` thực hiện `INSERT INTO app_logs` đồng bộ trên mỗi HTTP request, có thể gây tranh chấp lock trên SQLite hoặc tăng tải ghi PostgreSQL khi traffic cao.
   - *Giải pháp:* Ở Production đặt `LOG_DB_LEVEL=WARNING` (chỉ ghi cảnh báo/lỗi vào DB) hoặc đẩy log qua hàng đợi bất đồng bộ (QueueHandler / Redis worker) để ghi theo batch.

---

## 2. Security Review

### 2.1 Đánh giá Authentication, Authorization, Input Validation & Dữ liệu nhạy cảm

| Khía cạnh | Cơ chế hiện có trong hệ thống | Đánh giá |
| :--- | :--- | :--- |
| **Authentication** | • **Dev/Test:** OAuth 2.0 `client_credentials` + JWT bất đối xứng `RS256`/`ES256` (`app/api/oauth.py`, `app/api/auth.py`). Cấm thuật toán `none`/`HS256`, bắt buộc đủ 7 claims (`exp`, `nbf`, `iat`, `iss`, `aud`, `sub`, `jti`), so sánh `client_secret` bằng `hmac.compare_digest` (chống timing attack).<br>• **Production:** `ProdConfig` tự tắt `/oauth/tokens` nội bộ (`404 OAUTH_ENDPOINT_DISABLED`), xác thực Google OIDC ID Token qua JWKS (`https://www.googleapis.com/oauth2/v3/certs`), kiểm tra `aud == GOOGLE_CLIENT_ID`, `iss`, `email_verified`, `state`/`nonce` 1 lần trên Redis và `OAUTH_ALLOWED_NEXT_ORIGINS` (chống Open Redirect).<br>• **Thu hồi token:** RFC 7009 lưu `revoked:jti:<jti>` trên Redis với TTL bằng thời gian sống còn lại tới `exp`. | **Tốt** |
| **Authorization** | • **RBAC / Scope:** Decorator `@require_scopes(...)` áp dụng trên mọi endpoint nghiệp vụ (`players:read`, `players:sync`, `matches:read`, `static:read`); thiếu scope trả `403 INSUFFICIENT_SCOPE`.<br>• **Object-Level Authorization (BOLA):** `GET /sync-jobs/{jobId}` kiểm tra `job["createdBy"] == g.auth["sub"]`; nếu khác chủ sở hữu trả **`404 SYNC_JOB_NOT_FOUND`** (thay vì `403` để chống dò đoán sự tồn tại của `jobId`) và loại bỏ `createdBy` khỏi response. | **Tốt** |
| **Input Validation** | • **Pydantic strict + `extra="forbid"`** trên mọi JSON body & query params (trừ `GoogleCallbackQuery` dùng `extra="ignore"` theo chuẩn OIDC).<br>• **Allowlist định dạng & giới hạn kích thước:** `MAX_CONTENT_LENGTH = 1 MB` (`413`), cấm trùng query param (`DUPLICATE_QUERY_PARAMETER`), regex nghiêm ngặt cho `puuid` (1–78 ký tự), `matchId` (`^[A-Za-z0-9]{2,5}_\d{1,20}\Z`), `jobId` (1–64), `Riot ID` (`gameName <= 16`, `tagLine <= 5`), `Content-Type: application/json` (`415`).<br>• **Cursor Tampering:** Con trỏ phân trang ký **HMAC-SHA256** với `SECRET_KEY`; sửa 1 ký tự trả `400 INVALID_CURSOR`.<br>• **SQL Injection:** Toàn bộ truy vấn dùng SQLAlchemy 2.0 ORM / bound parameters, không ghép chuỗi SQL. | **Tốt** |
| **Xử lý thông tin nhạy cảm** | • `RIOT_API_KEY`, `SECRET_KEY`, `OAUTH_CLIENTS`, `GOOGLE_CLIENT_SECRET` nạp từ `.env` (đã `.gitignore`, không commit).<br>• Next.js BFF Proxy (`/api/lol/*`) giữ `BACKEND_CLIENT_SECRET` và JWT ở server-side, chặn trình duyệt gọi trực tiếp `/oauth/*`.<br>• Cấm truyền `access_token` qua query string (`401 TOKEN_IN_QUERY_FORBIDDEN`) để tránh lộ token vào access log / browser history.<br>• Google OAuth BFF dùng `ticket` 1 lần (TTL 60s) qua `POST /oauth/google/exchange`, header `Cache-Control: no-store`.<br>• Lỗi `500` trả RFC 9457 ẩn hoàn toàn stack trace và biến nội bộ (`test_unhandled_500_returns_rfc9457_without_stack_trace`). | **Tốt** |

---

### 2.2 Minh họa Kiểm thử Truy cập Trái phép & Truy cập Chéo Dữ liệu (BOLA)

Các kịch bản tấn công truy cập trái phép và bảo mật nâng cao đều đã được tự động hóa và pass 100% trong [`tests/integration/test_security_errors.py`](../tests/integration/test_security_errors.py), [`tests/integration/test_google_oauth.py`](../tests/integration/test_google_oauth.py), [`tests/integration/test_security_hardening.py`](../tests/integration/test_security_hardening.py) và [`tests/unit/test_alerts_and_log_retention.py`](../tests/unit/test_alerts_and_log_retention.py) (23/23 tests PASS):

1. **Truy cập chéo tài nguyên giữa 2 client (BOLA / IDOR — `test_sync_jobs_idempotency_cooldown_and_object_level_auth`):**
   - `demo-client` tạo sync job (`POST /api/v1/players/{puuid}/sync-jobs`) → nhận `202` với `jobId`.
   - `other-client` (có token hợp lệ và cùng scope `players:sync`) gọi `GET /api/v1/sync-jobs/{jobId}` → hệ thống kiểm tra `job["createdBy"] != "other-client"` và trả **`404 SYNC_JOB_NOT_FOUND`**, đồng thời ẩn trường `createdBy`.
2. **Leo thang đặc quyền / Thiếu Scope (`test_auth_and_rfc9457_errors`):**
   - `readonly-client` (chỉ có `matches:read`) gọi `POST /api/v1/players/{puuid}/sync-jobs` (yêu cầu `players:sync`) → bị chặn **`403 INSUFFICIENT_SCOPE`**.
3. **Giả mạo JWT & Token bị thu hồi (`test_jwt_verification_edge_cases`, `test_oauth_tokens_and_revocations`):**
   - Token ký `alg: none` hoặc `HS256` (algorithm confusion), hết hạn (`exp`), chưa hiệu lực (`nbf`), sai `aud`/`iss`, thiếu `jti`, hoặc gửi qua `?access_token=...` → đều bị từ chối **`401`**.
   - Token sau khi gọi `POST /api/v1/oauth/revocations` lập tức bị chặn **`401 TOKEN_REVOKED`** ở request kế tiếp.
4. **Tấn công Google OAuth (`test_google_oauth.py`):**
   - Tái sử dụng `state` (replay) → **`400 INVALID_OAUTH_STATE`**; sai `nonce` → **`401 INVALID_NONCE`**; email chưa xác minh (`email_verified=False`) → **`401 EMAIL_NOT_VERIFIED`**; `next` URL ngoài allowlist → **`400 DISALLOWED_REDIRECT_ORIGIN`**; tái sử dụng `ticket` → **`401 INVALID_OAUTH_TICKET`**.

---

### 2.3 Phân tích Rate Limiting, Logging & Các biện pháp bảo vệ

- **Rate Limiting:**
  - *Chiều gọi ra Riot API (`app/services/riot_client.py`):* Áp dụng **Token Bucket 2 tầng** (mặc định 20 req / 1s và 100 req / 120s) + tự động đọc `Retry-After` khi gặp `429`.
  - *Chiều gọi vào đồng bộ (`POST /sync-jobs`):* Cooldown nguyên tử bằng Redis `SET NX EX 120` theo từng `puuid` (`429 SYNC_COOLDOWN_ACTIVE` + header `Retry-After`) kết hợp `Idempotency-Key` chống spam tạo job trùng.
  - *Chiều gọi vào API tổng thể (`app/api/rate_limit.py`):* Đã bổ sung Redis rate limiter theo IP (`20 req/60s` cho `/api/v1/oauth/*`, `120 req/60s` cho `/api/v1/*`), trả chuẩn RFC 9457 `429 RATE_LIMIT_EXCEEDED` kèm `X-RateLimit-*` và `Retry-After`.
- **Observability (Metrics, Alerts, Traces & Logs):**
  - *Metrics & Alerts (`app/metrics.py`, `prometheus_alerts.yml`):* Xuất Prometheus RED metrics tại `GET /metrics` (`riftreview_http_request_duration_seconds_*`, `riftreview_http_errors_total`) và security counter `riftreview_security_events_total` (phát hiện DDoS/429 flood và SQLi/XSS/Path Traversal/SSTI qua `detect_injection_attempt()`).
  - *Traces (`app/tracing.py`):* Tích hợp OpenTelemetry `FlaskInstrumentor` (hỗ trợ W3C `traceparent` và OTLP HTTP tới Jaeger/Tempo).
  - *Logs (`app/logging_config.py`, `app/services/log_retention.py`, `app/cli.py`):* Mọi request gắn chung `trace_id` (đồng bộ từ OpenTelemetry span → `X-Trace-Id` → RFC 9457 `traceId` → `app_logs`), không lưu `Authorization` header hay secret, và **tự động xóa log quá 7 ngày** mỗi giờ (`LOG_RETENTION_DAYS=7`, `LOG_AUTO_PRUNE_ENABLED=true`) kết hợp lệnh thủ công `flask prune-logs --days 7`.

---

### 2.4 Tổng hợp Rủi ro & Trạng thái Khắc phục

| Mức độ | Rủi ro nhận diện | Trạng thái | Biện pháp đã triển khai |
| :---: | :--- | :---: | :--- |
| **Cao** | Thiếu rate limiting theo IP/client ở tầng API cho `/oauth/*` và `/api/v1/*` | **Đã xử lý** | Thêm middleware Redis [`app/api/rate_limit.py`](../app/api/rate_limit.py) gắn vào `before_request`: mặc định `20 req/60s/IP` cho `/api/v1/oauth/*` và `120 req/60s/IP` cho `/api/v1/*` (miễn `/health`, `/docs`), trả RFC 9457 `429 RATE_LIMIT_EXCEEDED` kèm `Retry-After` và `X-RateLimit-*`. |
| **Trung bình** | `pickle.load()` khi nạp `win_prob_model.pkl` (nguy cơ RCE) + đọc đĩa mỗi request | **Đã xử lý** | Loại bỏ hoàn toàn `pickle` trong [`app/ml/model.py`](../app/ml/model.py): lưu LightGBM dạng văn bản an toàn (`booster_.model_to_string()` + JSON `lgbm_json_v1`), ký **HMAC-SHA256** (`.sig`) bằng `SECRET_KEY` chống giả mạo và cache model trong RAM theo `(path, mtime)`. |
| **Trung bình** | Chưa thiết lập HTTP Security Headers | **Đã xử lý** | Bổ sung trong `after_request` tại [`app/__init__.py`](../app/__init__.py): `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` (trừ Swagger UI `/api/v1/docs`) và `Strict-Transport-Security` (HTTPS / `prod`). |
| **Trung bình** | Chưa có cơ chế dọn dẹp (retention) cho bảng `app_logs` | **Đã xử lý** | Triển khai tự động xóa log quá **7 ngày** (mặc định 1 tuần, throttle mỗi giờ qua Redis) tại [`app/services/log_retention.py`](../app/services/log_retention.py) + lệnh CLI `flask prune-logs --days 7` ([`app/cli.py`](../app/cli.py)) và đặt `LOG_DB_LEVEL = "WARNING"` ở `ProdConfig`. |
| **Thấp** | Rủi ro bật nhầm `ENABLE_DEV_OAUTH` (secret plaintext trong `.env`) ở Production | **Đã xử lý** | Thêm kiểm tra fail-fast trong `validate_config()` ([`app/config.py`](../app/config.py)): tự động raise `RuntimeError` nếu `ENABLE_DEV_OAUTH=True` khi `APP_ENV=prod`. |

*(Toàn bộ 5 biện pháp khắc phục đều đã được kiểm chứng tự động tại [`tests/integration/test_security_hardening.py`](../tests/integration/test_security_hardening.py) — 5/5 PASS.)*
