# Báo cáo Cuối kỳ — Dự án RiftReview (LoL Match History & Analytics API)

**Môn học / Đề tài:** Service-Oriented Architecture (SOA) — REST API Backend, ML Analytics & Web BFF  
**Nhóm thực hiện:** **Vũ Hải Linh**, **Đinh Phúc Hưng**  
**Ngày hoàn thành:** 2026-12-15

---

## 1. Tổng kết Kỹ thuật (Technical Summary)

### 1.1 Kiến trúc Hệ thống & Công nghệ
Hệ thống **RiftReview** được xây dựng theo kiến trúc **Layered RESTful API (`/api/v1`)** kết hợp **Next.js 15 BFF Proxy (`/api/lol/*`)** và **Polyglot Persistence**:
- **Backend API (Flask 3 + SQLAlchemy 2 + Pydantic 2):** Tách 4 tầng rõ ràng (`app/api/` → `app/services/` & `app/ml/` → `app/models.py` + `extensions.py`), quản lý lược đồ DB bằng **Alembic** (`migrations/versions/`).
- **Lưu trữ đa dạng (PostgreSQL/SQLite + Redis/FakeRedis):**
  - 6 bảng dữ liệu bền vững: `players`, `matches`, `match_participants`, `match_timelines`, `static_assets`, `app_logs`.
  - Redis lưu trạng thái tạm thời có TTL: cache hồ sơ (`300s`), `sync-jobs` & `Idempotency-Key` (`24h`), cooldown (`120s`), blacklist `jti` bị thu hồi, `state`/`nonce`/ticket Google OAuth và bộ đếm Rate Limit.
- **Chế độ vận hành linh hoạt:** Hỗ trợ `DevLiteConfig` (SQLite + FakeRedis + Thread, chạy offline không cần Docker), `DevConfig` (PostgreSQL + Redis + RQ Worker) và `ProdConfig` (khóa Dev OAuth, bật Google OIDC, `LOG_DB_LEVEL=WARNING`).

### 1.2 Các Chuẩn & Mẫu Thiết kế API đã Triển khai
- **Contract-First (OpenAPI 3.0.3):** Hợp đồng [`docs/openapi.yaml`](./openapi.yaml) phục vụ qua Swagger UI (`/api/v1/docs/`), kèm Postman Collection v2.1 (20 mục, gồm 11 Error Paths).
- **Bảo mật OAuth 2.0 & Hardening:**
  - Dev/Test: OAuth 2.0 `client_credentials` ký JWT **`RS256`** (`POST /oauth/tokens`), thu hồi theo `jti` chuẩn **RFC 7009** (`POST /oauth/revocations`).
  - Production: **Google OIDC Authorization Code Flow** (`/oauth/google/login` → `/callback` → `/exchange`) xác thực ID Token qua Google JWKS, `state`/`nonce` và one-time `ticket`.
  - Phân quyền `@require_scopes(...)`, kiểm tra sở hữu tài nguyên (BOLA) trên `sync-jobs` (`404` khi khác `sub`), cấm `access_token` qua query string, Redis Rate Limiting (`429`), và HTTP Security Headers (`CSP`, `X-Frame-Options`, `nosniff`, `HSTS`).
- **Độ tin cậy & Hiệu năng API:**
  - **Async Request-Reply (`202 Accepted` + `Location`):** Đồng bộ trận đấu nền qua RQ/Thread.
  - **`Idempotency-Key` (`UUIDv4`):** Replay `202`, chặn song song `409`, chặn đổi payload `422`.
  - **Keyset Cursor Pagination ký HMAC-SHA256** và **Conditional Caching (`ETag` / `304`)** cho Static Catalogs.
  - **RFC 9457 (`application/problem+json`):** Chuẩn hóa mọi lỗi `4xx`/`5xx` kèm `traceId`, ẩn stack trace lỗi `500`.
- **Tích hợp Riot API & ML Pipeline (LightGBM):**
  - `RiotClient` định tuyến 14 khu vực + Token Bucket 2 tầng + retry `429 Retry-After`; lazy-fetch `match_timelines`.
  - Crawler BFS (`flask crawl-matches`) thu thập dữ liệu Ranked Solo thật (`vn2`), trích xuất **18 features**, thống kê kèo đường & scaling 3 pha (*Leave-One-Match-Out* + *Monotonic Constraints*), huấn luyện `LGBMClassifier` (**`ROC-AUC = 0.8898`**, **`LogLoss = 0.416`** trên `180` train / `45` val), lưu dạng **JSON `lgbm_json_v1` + HMAC-SHA256** (thay `pickle`, cache RAM) và đóng gói sẵn tại `app/ml/artifacts/win_prob_model.pkl` để suy luận Win Probability, **WPA%** 10 người chơi và 5 kèo đi đường trong `GET /matches/{matchId}/review`.
- **Observability 3 Trụ cột (Metrics – Traces – Logs) & Alerting:**
  - **Metrics & Alerts:** Prometheus RED metrics tại `GET /metrics` (`prometheus-flask-exporter`, gom nhóm `url_rule`, cấu hình [`prometheus.yml`](../prometheus.yml) và luật cảnh báo [`prometheus_alerts.yml`](../prometheus_alerts.yml)).
  - **Traces:** OpenTelemetry `FlaskInstrumentor` hỗ trợ W3C `traceparent` và OTLP HTTP tới Jaeger.
  - **Logs & Retention:** `DatabaseLogHandler` ghi log xuống bảng `app_logs`, liên kết đồng nhất qua `trace_id` (`X-Trace-Id`), kèm tự động dọn log quá hạn (`app/services/log_retention.py` & `flask prune-logs`).
- **Đóng gói Docker Compose & GitHub Actions CI/CD:**
  - Bộ 5 container chuẩn hóa trong [`docker-compose.yml`](../docker-compose.yml) (`postgres:15-alpine`, `redis:7-alpine`, `api` Gunicorn, `worker` RQ `sync`, `frontend` Next.js 15 standalone) khởi chạy sạch từ đầu trong **`146.8s`** (`< 3 phút`).
  - Pipeline CI/CD tự động tại [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) (`backend-test`, `frontend-build`, `docker-e2e` chạy Newman) và [`.github/workflows/cd.yml`](../../.github/workflows/cd.yml) (build & publish Docker images lên **GHCR `ghcr.io`**), kèm tài liệu chuyển đổi [`docs/migration_plan.md`](./migration_plan.md).

### 1.3 Kết quả Kiểm thử & Đo đạc
- **Automated Testing (`pytest --cov=app`):** **120/120 tests PASS** (`18` test files, `0` failed), độ phủ toàn ứng dụng đạt **92.83% (~93%)** (`3,305` statements, `237` missed — vượt ngưỡng `>= 85%`).
- **API Contract E2E (Postman / Newman trên Docker Compose):** **31/31 requests**, **42/42 assertions PASS (`0` failed)** trong `2.8s` (latency trung bình **`15 ms`**), chạy tự động trong GitHub Actions CI.
- **Load Test (Locust — 30 concurrent users, 20s, 510 requests):** Throughput **75.96 req/s**, **0.00% error rate**, **p50 = 15 ms**, **p95 = 200 ms**.
- **CI/CD & Docker:** Toàn bộ workflows CI & CD trên `main` đều **PASS (`success`)**; cold build + khởi chạy 5 containers mất **`146.8s`**.

---

## 2. Hạn chế của Hệ thống (Limitations)

1. **Chưa cache `summary` & `analytics` trên Redis:** Trong bài đo tải, `GET /players/{puuid}/matches` có `p95 = 320 ms` (do tính lại `summary` qua SQL ở mỗi trang) và `GET /matches/{matchId}/review` có `p95 = 190 ms` (do suy luận lại WPA% dù trận đấu đã bất biến).
2. **Khoảng trống kiểm thử E2E trình duyệt (UI):** Backend + Docker Compose (`PostgreSQL 15` + `Redis 7` + `RQ Worker` + `Next.js BFF`) đã được kiểm thử tự động trong CI bằng `pytest` + Newman, tuy nhiên tương tác giao diện trình duyệt vẫn chưa có bộ test tự động bằng Playwright/Cypress.
3. **Giới hạn dữ liệu Riot Match-V5 Timeline:** Riot chỉ trả tọa độ tướng mỗi 60 giây và không có sự kiện hồi sinh (`revive`), nên giao diện Minimap phải nội suy vị trí theo sự kiện (`CHAMPION_KILL`, `ELITE_MONSTER_KILL`, `BUILDING_KILL`) và ước lượng thời gian hồi sinh theo cấp độ.
4. **Đóng gói Observability & Cloud Deployment:** `docker-compose.yml` đã gộp trọn bộ 5 service cốt lõi và CD đã tự động đẩy image lên GHCR, nhưng chưa gộp thêm container Prometheus/Jaeger vào chung `docker-compose.yml` và chưa gắn bước auto-deploy lên cloud/VPS công khai.
5. **Quy mô tập huấn luyện ML:** Mô hình đóng gói đã học trên `225` trận Ranked Solo thật (`AUC = 0.8898`), nhưng để dự đoán sát hơn theo từng bản vá mới vẫn cần crawl định kỳ quy mô lớn hơn (`1.000+` trận) và tinh chỉnh theo từng nhóm rank.

---

## 3. Bài học Kinh nghiệm (Lessons Learned)

1. **Contract-First & Schema Testing giảm sai lệch API–Docs:** Viết `openapi.yaml` trước kết hợp test tự động (`test_openapi_spec.py` dùng `openapi-spec-validator`) và Newman E2E trên CI giúp phát hiện ngay các lỗi `$ref` sai, biến môi trường script (`pm.variables`) hoặc route mới chưa cập nhật vào tài liệu.
2. **An toàn Deserialize & Bảo mật từ thiết kế:** Việc phát hiện sớm rủi ro RCE của `pickle.load()` giúp nhóm chuyển sang định dạng văn bản `lgbm_json_v1` kèm chữ ký **HMAC-SHA256** và cache RAM — vừa an toàn hơn vừa nhanh hơn. Tương tự, `validate_config()` fail-fast ngay lúc khởi động giúp tránh lỗi bật nhầm `ENABLE_DEV_OAUTH=true` ở Production.
3. **Observability chỉ phát huy khi có Correlation ID thống nhất:** Gắn cùng một `trace_id` từ OpenTelemetry span sang `X-Trace-Id`, RFC 9457 `traceId` và bảng `app_logs` giúp khoanh vùng sự cố từ biểu đồ Prometheus → Trace → Log DB chỉ trong vài giây.
4. **Chống Data Leakage & Memorization trong bài toán ML chuỗi thời gian:** Chia tập train/validation theo `match_id`, áp dụng **Leave-One-Match-Out** cho `MatchupStatsStore`, nâng `min_child_samples = 60` và gắn **Monotonic Constraints** giúp loại bỏ hiện tượng học vẹt từng trận (tăng `AUC` từ `0.8555` → `0.8898`).
5. **Tách chế độ `DevLite` song song Docker Compose giúp phát triển & demo an toàn:** Nhờ giữ `SQLite + FakeRedis` song song với `Docker Compose (PostgreSQL 15 + Redis 7 + RQ)`, nhóm vừa chạy `120` tests cục bộ cực nhanh, vừa kiểm chứng môi trường thật tự động trên CI, lại có phương án dự phòng offline `100%` khi demo.

---

## 4. Đóng góp Cá nhân (Individual Contributions)

| Thành viên | Vai trò chính | Đóng góp cụ thể trong dự án |
| :--- | :--- | :--- |
| **Vũ Hải Linh** | **Backend Core, Security, Observability & QA/Testing** | • Thiết kế & triển khai Flask App Factory (`app/__init__.py`), SQLAlchemy Models (`app/models.py`, bao gồm `AppLog`), Alembic Migrations (`migrations/`).<br>• Xây dựng hệ thống xác thực & bảo mật: OAuth 2.0 `client_credentials` (`RS256`), Google OIDC JWKS (`/oauth/google/*`), RFC 7009 revocation, `@require_scopes`, BOLA trên `sync-jobs`, Redis Rate Limiter (`rate_limit.py`), HTTP Security Headers, `validate_config()` và chuyển ML bundle sang JSON + HMAC `.sig`.<br>• Triển khai RFC 9457 Error Handling (`errors.py`), `Idempotency-Key` (`idempotency.py`), Keyset Cursor Pagination ký HMAC (`pagination.py`) và API `/matches/{matchId}/review`.<br>• Tích hợp Observability: Prometheus RED (`/metrics`) & Alerts (`prometheus_alerts.yml`), OpenTelemetry (`tracing.py`), Database Logging & Auto Retention (`logging_config.py`, `log_retention.py`).<br>• Xây dựng `openapi.yaml` + Swagger UI, Postman Collection (31 requests), kịch bản Locust (`locustfile.py`), khung Frontend Next.js 15 + Minimap, bộ test `pytest` và các báo cáo QA/Security/API Docs. |
| **Đinh Phúc Hưng** | **Riot Integration, ML Pipeline, Frontend Review, Docker & CI/CD** | • Nghiên cứu & triển khai `RiotClient` (`riot_client.py`): định tuyến 14 khu vực (`platform`/`regional`), Token Bucket 2 tầng theo host và xử lý `429 Retry-After`.<br>• Xây dựng các service tích hợp: `player_service.py` (Cache-Aside Redis → DB → Riot), `sync_service.py` (dedup `match_id`, RQ Worker / Thread fallback, cooldown 120s), `timeline_service.py` (lazy-fetch & chuẩn hóa Match-V5 Timeline), `ddragon_service.py` (`ETag` / `304`) và CLI `seed-demo` / `clear-demo`.<br>• Xây dựng & huấn luyện ML Pipeline (`app/ml/`): Crawler Bot (`crawler_service.py`) thu thập `225` trận Ranked Solo thật `vn2`, `stats_store.py` (Leave-One-Match-Out), `features.py` (18 features & nội suy timestamp `before`/`after`), tối ưu `model.py` (`monotone_constraints`, `min_child_samples=60` đạt `AUC = 0.8898 / LogLoss = 0.416`) và đóng gói `app/ml/artifacts/win_prob_model.pkl` (`lgbm_json_v1`).<br>• Hoàn thiện Frontend Next.js 15: BFF server-side JWT fallback (`bff-auth.ts`), nâng cấp Match Review hiển thị badge `WPA%` + `MVP` cho 10 người chơi (`TeamSnapshotColumn.tsx`) và bảng 5 kèo đi đường đầu trận (`LaneMatchupsPanel.tsx`).<br>• Đóng gói **Docker Compose 5 services** (`Dockerfile`, `docker-entrypoint.sh`, `frontend/Dockerfile`, `docker-compose.yml`), thiết lập **GitHub Actions CI/CD** (`.github/workflows/ci.yml` tích hợp Newman E2E & `cd.yml` publish GHCR), viết tài liệu [`migration_plan.md`](./migration_plan.md) và tổng hợp bằng chứng/báo cáo tiến độ. |
