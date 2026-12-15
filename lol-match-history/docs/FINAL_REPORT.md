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
  - Crawler BFS (`flask crawl-matches`), trích xuất **18 features**, thống kê kèo đường & scaling 3 pha (Leave-One-Match-Out), huấn luyện `LGBMClassifier` lưu dạng **JSON + HMAC-SHA256** (thay `pickle`, cache RAM) để suy luận Win Probability & **WPA%** trong `GET /matches/{matchId}/review`.
- **Observability 3 Trụ cột (Metrics – Traces – Logs):**
  - **Metrics:** Prometheus RED metrics tại `GET /metrics` (`prometheus-flask-exporter`, gom nhóm `url_rule`, cấu hình [`prometheus.yml`](../prometheus.yml)).
  - **Traces:** OpenTelemetry `FlaskInstrumentor` hỗ trợ W3C `traceparent` và OTLP HTTP tới Jaeger.
  - **Logs:** `DatabaseLogHandler` ghi log xuống bảng `app_logs`, liên kết đồng nhất qua `trace_id` (`X-Trace-Id`).

### 1.3 Kết quả Kiểm thử & Đo đạc
- **Automated Testing (`pytest --cov=app`):** **113/113 tests PASS** (`11.34s`), độ phủ toàn ứng dụng đạt **93%** (`3,164` statements, `209` missed — vượt ngưỡng `>= 85%`).
- **Load Test (Locust — 30 concurrent users, 20s, 510 requests):** Throughput **75.96 req/s**, **0.00% error rate**, **p50 = 15 ms**, **p95 = 200 ms**.

---

## 2. Hạn chế của Hệ thống (Limitations)

1. **Chưa cache `summary` & `analytics` trên Redis:** Trong bài đo tải, `GET /players/{puuid}/matches` có `p95 = 320 ms` (do tính lại `summary` qua SQL ở mỗi trang) và `GET /matches/{matchId}/review` có `p95 = 190 ms` (do suy luận lại WPA% dù trận đấu đã bất biến).
2. **Khoảng trống kiểm thử E2E & Worker thật:** Bộ test `pytest` chạy với `SYNC_MODE=inline` và `FakeRedis`, chưa chạy tự động với **RQ Worker + PostgreSQL** thật trong CI; Frontend Next.js mới kiểm tra `typecheck`/`build`, chưa có bộ E2E trình duyệt (Playwright).
3. **Giới hạn dữ liệu Riot Match-V5 Timeline:** Riot chỉ trả tọa độ tướng mỗi 60 giây và không có sự kiện hồi sinh (`revive`), nên giao diện Minimap phải nội suy vị trí theo sự kiện (`CHAMPION_KILL`, `ELITE_MONSTER_KILL`, `BUILDING_KILL`) và ước lượng thời gian hồi sinh theo cấp độ.
4. **Đóng gói triển khai:** Mới có cấu hình riêng lẻ (`prometheus.yml`, Docker commands cho Postgres/Redis/Prometheus/Jaeger), chưa có file `docker-compose.yml` gộp toàn bộ stack (Backend + RQ Worker + Frontend + DB + Observability) khởi chạy bằng một lệnh.
5. **Quy mô tập huấn luyện ML:** Độ chính xác của mô hình LightGBM phụ thuộc số lượng trận crawl thực tế từ Riot API (mặc định demo chỉ seed 10 trận và fallback sang heuristic khi thiếu model).

---

## 3. Bài học Kinh nghiệm (Lessons Learned)

1. **Contract-First & Schema Testing giảm sai lệch API–Docs:** Viết `openapi.yaml` trước kết hợp test tự động (`test_openapi_spec.py` dùng `openapi-spec-validator`) giúp phát hiện ngay các lỗi `$ref` sai hoặc route mới chưa cập nhật vào tài liệu.
2. **An toàn Deserialize & Bảo mật từ thiết kế:** Việc phát hiện sớm rủi ro RCE của `pickle.load()` giúp nhóm chuyển sang định dạng văn bản của LightGBM kèm chữ ký **HMAC-SHA256** và cache RAM — vừa an toàn hơn vừa nhanh hơn. Tương tự, `validate_config()` fail-fast ngay lúc khởi động giúp tránh lỗi bật nhầm `ENABLE_DEV_OAUTH=true` ở Production.
3. **Observability chỉ phát huy khi có Correlation ID thống nhất:** Gắn cùng một `trace_id` từ OpenTelemetry span sang `X-Trace-Id`, RFC 9457 `traceId` và bảng `app_logs` giúp khoanh vùng sự cố từ biểu đồ Prometheus → Trace → Log DB chỉ trong vài giây.
4. **Chống Data Leakage trong bài toán ML chuỗi thời gian:** Chia tập train/validation theo `match_id` (thay vì chia ngẫu nhiên theo frame) và áp dụng **Leave-One-Match-Out** cho `MatchupStatsStore` là bắt buộc để kết quả đánh giá không bị ảo.
5. **Tách chế độ `DevLite` giúp phát triển và kiểm thử mượt mà:** Nhờ giữ `SQLite + FakeRedis` song song với `PostgreSQL + Redis + RQ`, mọi thành viên có thể chạy 113 unit/integration tests trong ~11 giây mà không phụ thuộc hạ tầng ngoài.

---

## 4. Đóng góp Cá nhân (Individual Contributions)

| Thành viên | Vai trò chính | Đóng góp cụ thể trong dự án |
| :--- | :--- | :--- |
| **Vũ Hải Linh** | **Backend Core, Security, Observability & QA/Testing** | • Thiết kế & triển khai Flask App Factory (`app/__init__.py`), SQLAlchemy Models (`app/models.py`, bao gồm `AppLog`), Alembic Migrations (`migrations/`).<br>• Xây dựng hệ thống xác thực & bảo mật: OAuth 2.0 `client_credentials` (`RS256`), Google OIDC JWKS (`/oauth/google/*`), RFC 7009 revocation, `@require_scopes`, BOLA trên `sync-jobs`, Redis Rate Limiter (`rate_limit.py`), HTTP Security Headers và `validate_config()`.<br>• Triển khai RFC 9457 Error Handling (`errors.py`), `Idempotency-Key` (`idempotency.py`), Keyset Cursor Pagination ký HMAC (`pagination.py`) và API `/matches/{matchId}/review`.<br>• Tích hợp Observability: Prometheus RED (`/metrics`), OpenTelemetry (`tracing.py`), Database Logging (`logging_config.py`, `prune-logs`).<br>• Xây dựng `openapi.yaml` + Swagger UI, Postman Collection (20 items), kịch bản Locust (`locustfile.py`), bộ test `pytest` (113 tests, 93% coverage) và các báo cáo QA/Security/API Docs. |
| **Đinh Phúc Hưng** | **Riot Integration, ML Pipeline & Frontend Next.js BFF** | • Nghiên cứu & triển khai `RiotClient` (`riot_client.py`): định tuyến 14 khu vực (`platform`/`regional`), Token Bucket 2 tầng và xử lý `429 Retry-After`.<br>• Xây dựng các service tích hợp: `player_service.py` (Cache-Aside Redis → DB → Riot), `sync_service.py` (dedup `match_id`, RQ Worker / Thread fallback, cooldown 120s), `timeline_service.py` (lazy-fetch & chuẩn hóa Match-V5 Timeline) và `ddragon_service.py` (`ETag` / `304`).<br>• Xây dựng ML Pipeline (`app/ml/`): Crawler Bot (`crawler_service.py`), `stats_store.py` (Leave-One-Match-Out), `features.py` (18 features & nội suy timestamp), `model.py` (LightGBM Win Probability, HMAC JSON bundle & WPA%), và script `flask seed-demo`.<br>• Phát triển Frontend **Next.js 15 + Tailwind CSS** (`frontend/`): BFF Proxy `/api/lol/*` quản lý JWT server-side, trang tra cứu Riot ID & lịch sử đấu phân trang cursor/bộ lọc, và trang Match Review tương tác (đồ thị Win Probability, Highlights, bảng điểm và Minimap tọa độ 10 tướng theo sự kiện). |
