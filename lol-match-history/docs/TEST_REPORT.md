# Báo cáo Kiểm thử Hệ thống (Test Report) — RiftReview API

**Hệ thống:** RiftReview — LoL Match History & Analytics API (`/api/v1`)  
**Ngày thực thi:** 2026-12-15  
**Môi trường kiểm thử:** Linux, Python `3.14.4`, `pytest 9.2.0`, `pytest-cov 7.1.0`, `Locust 2.47.0`, Flask `3.1.3` (`TestConfig`: SQLite `:memory:` + `FakeRedis` + `SYNC_MODE=inline`; Load Test: `DevLite` SQLite + `FakeRedis`)

---

## 1. Tổng hợp Kết quả Thực thi (Executive Summary)

| Hạng mục Kiểm thử | Công cụ | Số lượng / Tải | Kết quả | Thời gian |
| :--- | :--- | :---: | :---: | :---: |
| **Functional / Unit Tests** | `pytest` (`tests/unit/`, 14 files) | **44 tests** | **44 PASSED (100%)** | — |
| **Integration & Contract Tests** | `pytest` (`tests/integration/`, 4 files) | **76 tests** | **76 PASSED (100%)** | — |
| **Security & Hardening Tests** | `pytest` (`test_security_*`, `test_google_oauth`) | **20 tests** *(trong nhóm Integration)* | **20 PASSED (100%)** | — |
| **Tổng bộ Test Tự động** | `pytest --cov=app --cov-fail-under=85` | **120 tests** *(18 files)* | **120 PASSED / 0 FAILED** | **~11–31s** |
| **Code Coverage** | `pytest-cov` | `3,305` statements | **92.83% (~93%)** *(237 missed)* | — |
| **API Contract E2E (Docker + CI)** | `Newman` (`riftreview_api_v1.postman_collection.json`) | **31 requests / 42 assertions** | **42 PASSED / 0 FAILED** *(avg 15ms)* | **2.8s** |
| **Frontend Build & Typecheck (CI)** | `tsc --noEmit` & `next build` (standalone) | Next.js `15.5.29` | **0 lỗi TypeScript / Build PASS** | — |
| **Performance / Load Test** | `Locust` (`tests/load/locustfile.py`) | **30 VUs**, 20s, **510 reqs** | **0.00% error, 75.96 req/s** | **20s** |

> ![Pytest Full Suite & Coverage Summary](../screenshot/Week%2015/pytest.png)

---

## 2. Kiểm thử Chức năng (Functional / Unit Tests)

**Phạm vi:** Kiểm tra logic nghiệp vụ từng module dịch vụ, ML pipeline, OpenAPI contract, Prometheus metrics, OpenTelemetry tracing, logging và CLI.

| Test File | Chức năng kiểm thử | Số test | Kết quả |
| :--- | :--- | :---: | :---: |
| `tests/unit/test_match_review_api.py` | Bảng điểm 10 người, lazy-fetch timeline, đối xứng `focusPuuid`, WPA% | 6 | PASS |
| `tests/unit/test_riot_client.py` | Định tuyến 14 khu vực, Token Bucket rate limiter, retry `429 Retry-After` | 5 | PASS |
| `tests/unit/test_openapi_spec.py` | Validate chuẩn OAS 3.0.3, 100% route `/api/v1/*`, đối chiếu response schema | 4 | PASS |
| `tests/unit/test_sync_and_timeline_service.py` | Đồng bộ bất đồng bộ, dedup `match_id`, chuẩn hóa Match-V5 Timeline | 4 | PASS |
| `tests/unit/test_db_logging.py` | Ghi structured log xuống bảng `app_logs`, liên kết `trace_id` | 4 | PASS |
| `tests/unit/test_alerts_and_log_retention.py` | Luật cảnh báo Prometheus (`prometheus_alerts.yml`) & tự động dọn log quá hạn | 3 | PASS |
| `tests/unit/test_ddragon_service.py` | Cache Data Dragon, `ETag` / `304 Not Modified`, offline fallback | 3 | PASS |
| `tests/unit/test_ml_pipeline.py` | Leave-One-Match-Out stats, trích xuất 18 features, huấn luyện LightGBM & inference | 3 | PASS |
| `tests/unit/test_tracing.py` | Tạo span OpenTelemetry, đồng bộ `X-Trace-Id`, lan truyền W3C `traceparent` | 3 | PASS |
| `tests/unit/test_metrics.py` | Xuất Prometheus RED metrics (`/metrics`), gom nhóm `url_rule`, tách registry | 2 | PASS |
| `tests/unit/test_crawler_service.py` | Snowball BFS crawler, lọc trận hợp lệ | 2 | PASS |
| `tests/unit/test_player_service.py` | Chiến lược Cache-Aside (`Redis → DB → Riot API`) | 2 | PASS |
| `tests/unit/test_logging.py` | Request access log gắn `trace_id`, không lộ token, không trùng handler | 2 | PASS |
| `tests/unit/test_cli_seed_demo.py` | Lệnh CLI `seed-demo` tạo dữ liệu mẫu đầy đủ | 1 | PASS |

**Lệnh thực thi:**
```bash
.venv/bin/pytest tests/unit/ -v
```

---

## 3. Kiểm thử Tích hợp (Integration Tests)

**Phạm vi:** Kiểm tra luồng End-to-End qua Flask HTTP client kết hợp SQLAlchemy, Redis/FakeRedis, Pydantic validation, chuẩn lỗi RFC 9457 và Postman Collection.

| Test File | Kịch bản kiểm thử tích hợp | Số case | Kết quả |
| :--- | :--- | :---: | :---: |
| `tests/integration/test_edge_cases.py` | Biên độ dài `gameName` (≤16), `tagLine` (≤5), `puuid` (≤78), `matchId`, `jobId`, `patch`, giới hạn body `413` (>1MB), config & CLI bounds | 56 | PASS |
| `tests/integration/test_security_errors.py` | Swagger UI/OpenAPI, `/health` (`200` & `503 degraded`), Cursor Pagination + lọc, `sync-jobs` Idempotency replay (`202`) / conflict (`409`) / cooldown (`429`), RFC 9457 (`400`/`404`/`405`/`415`/`422`/`500`) | 9 | PASS |
| `tests/integration/test_google_oauth.py` | Full flow Google OIDC (`/login` → `/callback` → `/exchange`), `state` & `ticket` dùng 1 lần, gọi API bằng Google ID Token | 6 | PASS |
| `tests/integration/test_security_hardening.py` | Redis Rate Limiter (`429`), HTTP Security Headers, LightGBM JSON + HMAC `.sig`, `flask prune-logs`, `ProdConfig` guard | 5 | PASS |

**Lệnh thực thi:**
```bash
.venv/bin/pytest tests/integration/ -v
```

---

## 4. Kiểm thử Bảo mật (Security Tests)

**Phạm vi:** Đánh giá khả năng chống truy cập trái phép, giả mạo token, truy cập chéo dữ liệu (BOLA/IDOR), brute-force, và rò rỉ thông tin nhạy cảm.

| Kịch bản kiểm thử bảo mật | Cơ chế phòng vệ kiểm chứng | Kết quả thực thi | Trạng thái |
| :--- | :--- | :--- | :---: |
| **Algorithm Confusion (`alg: none`, `HS256`)** | Allowlist `["RS256", "ES256"]` tại `decode_token` | Trả `401 INVALID_TOKEN` (RFC 9457) | PASS |
| **Token hết hạn / Chưa hiệu lực / Sai `iss`, `aud` / Thiếu `jti`** | `jwt.decode(..., options={"require": [...]})` | Trả `401 TOKEN_EXPIRED` / `401 INVALID_TOKEN` | PASS |
| **Truyền token qua Query String (`?access_token=...`)** | Chặn tại `authenticate_request()` | Trả `401 TOKEN_IN_QUERY_FORBIDDEN` | PASS |
| **Dùng lại token đã thu hồi (RFC 7009)** | Blacklist `revoked:jti:<jti>` trên Redis | Trả `401 TOKEN_REVOKED` | PASS |
| **Thiếu Scope (`readonly-client` gọi `POST /sync-jobs`)** | `@require_scopes("players:sync")` | Trả `403 INSUFFICIENT_SCOPE` | PASS |
| **Truy cập chéo Job (BOLA: `other-client` đọc job của `demo-client`)** | So sánh `job["createdBy"] == g.auth["sub"]` | Trả `404 SYNC_JOB_NOT_FOUND` (ẩn `createdBy`) | PASS |
| **Giả mạo Google OIDC (`state` replay, `nonce` sai, `email_verified=false`, `next` lạ)** | Redis one-time `state`/`ticket` + `OAUTH_ALLOWED_NEXT_ORIGINS` | Trả `400` / `401` tương ứng | PASS |
| **Brute-force / Spam API (`/oauth/tokens` & `/api/v1/*`)** | Redis Rate Limiter (`20 req/60s` & `120 req/60s`) | Trả `429 RATE_LIMIT_EXCEEDED` + `Retry-After` | PASS |
| **Sửa đổi file model ML (`win_prob_model.pkl`)** | LightGBM JSON + chữ ký HMAC-SHA256 (`.sig`) | Từ chối load file giả mạo, fallback an toàn | PASS |
| **Lỗi nội bộ `500` & HTTP Security Headers** | RFC 9457 ẩn stack trace + `CSP`/`X-Frame-Options`/`nosniff` | Không lộ secret/Traceback, đủ headers | PASS |

---

## 5. Kiểm thử Hiệu năng (Performance / Load Tests)

### 5.1 Điều kiện Thực nghiệm
- **Kịch bản:** [`tests/load/locustfile.py`](../tests/load/locustfile.py) (Locust `2.47.0` `--headless`).
- **Môi trường:** Flask dev server đơn tiến trình (`127.0.0.1:5055`, `--no-reload`, `DevLite` SQLite + `FakeRedis`, dữ liệu từ `flask seed-demo`).
- **Tải giả lập:** **30 concurrent users**, tốc độ tăng tải **5 users/giây**, thời lượng **20 giây**, thời gian nghỉ giữa request `0.1–0.4s`.

### 5.2 Kết quả Đo đạc Thực tế

| Endpoint | # Reqs | # Fails (Error Rate) | Avg (ms) | p50 (ms) | p95 (ms) | Max (ms) | Throughput (req/s) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `GET /api/v1/health` | 47 | 0 (0.00%) | 19 | 5 | 140 | 178 | 7.00 |
| `GET /api/v1/regions/:region/players/:riotId` | 98 | 0 (0.00%) | 20 | 5 | 140 | 166 | 14.60 |
| `GET /api/v1/static-catalogs/latest` | 30 | 0 (0.00%) | 14 | 11 | 35 | 52 | 4.47 |
| `GET /api/v1/static-catalogs/latest (304 ETag)` | 77 | 0 (0.00%) | 30 | 10 | 140 | 179 | 11.47 |
| `GET /api/v1/matches/:matchId/review` | 76 | 0 (0.00%) | 37 | 22 | 190 | 221 | 11.32 |
| `GET /api/v1/players/:puuid/matches` | 152 | 0 (0.00%) | 82 | 34 | 320 | 425 | 22.64 |
| `POST /api/v1/oauth/tokens` | 30 | 0 (0.00%) | 133 | 150 | 190 | 187 | 4.47 |
| **Tổng hợp (Aggregated)** | **510** | **0 (0.00%)** | **49** | **15** | **200** | **425** | **75.96 req/s** |

- **Nhận xét:** Với 30 người dùng đồng thời trên 1 process đơn luồng, hệ thống đạt **75.96 req/s**, **0.00% lỗi**, **p50 = 15 ms**, **p95 = 200 ms**. Sau bài load test này, hệ thống đã được bổ sung cache RAM cho ML model (`app/ml/model.py`) để giảm chi phí I/O đọc đĩa trên `/review`.

> ![Locust Load Test Result](../screenshot/Week%2015/locust_terminal.png)
 
* Request/s
> ![Observability Metrics & Traces](../screenshot/Week%2015/prometheus_rate.png)

* Latency p95
> ![Observability Metrics & Traces](../screenshot/Week%2015/prometheus_p95.png)

---

## 6. Kết luận Nghiệm thu

- Toàn bộ **120/120** bài kiểm thử tự động (`pytest`: Functional, Integration, Security, OpenAPI Contract, Metrics, Tracing, Alerts & Log Retention) đều **PASS (100%)**, độ phủ mã nguồn đạt **92.83% (~93%)** (vượt chuẩn `>= 85%`).
- Bộ kiểm thử hợp đồng **Newman E2E** chạy trực tiếp trên stack **Docker Compose 5 containers** (`PostgreSQL 15 + Redis 7 + API + RQ Worker + Next.js`) đạt **31/31 requests, 42/42 assertions PASS (0 failed, avg 15 ms)** và đã tích hợp chạy tự động trên **GitHub Actions CI/CD** (`.github/workflows/ci.yml` & `cd.yml` → GHCR).
- Hiệu năng tải 30 concurrent users đạt **75.96 req/s**, **0.00% error rate**, `p50 = 15 ms`, `p95 = 200 ms`.
