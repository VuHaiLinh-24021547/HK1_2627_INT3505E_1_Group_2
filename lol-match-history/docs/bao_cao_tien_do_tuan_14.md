# BÁO CÁO TIẾN ĐỘ TUẦN 14 — TECHNICAL EVALUATION (GIAI ĐOẠN 1)

- **Môn học:** INT3505E — Thiết kế & Phát triển RESTful API (Nhóm 2)
- **Đề tài:** **RiftReview** — Hệ thống Tra cứu Lịch sử Đấu & Phân tích Xác suất Thắng Liên Minh Huyền Thoại
- **Thành viên:** Vũ Hải Linh, Đinh Phúc Hưng
- **Repository GitHub:** https://github.com/VuHaiLinh-24021547/HK1_2627_INT3505E_1_Group_2
- **OpenAPI Spec / Swagger UI:** `lol-match-history/docs/openapi.yaml` (OpenAPI `3.0.3`, `48` ví dụ) — phục vụ tại `GET /api/v1/docs` và `GET /api/v1/openapi.yaml`
- **Commit / PR đối chiếu:** PR `#2` (`3284fe4`), PR `#3` (`509ae86`), PR `#4` (`8ce97c8`, `81a7ea9`, `37b8249`), PR `#5` (`cfcefb7`), nhánh `dinh-phuc-hung` (`8964e63`)

---

## 1. Công việc đã hoàn thành (kèm bằng chứng & phân công)

### 1.1. Phạm vi MVP, Thiết kế API & Kiến trúc
Toàn bộ nghiệp vụ cốt lõi đã cam kết trong MVP hoạt động đầy đủ theo kiến trúc phân lớp rõ ràng: **Next.js 15 BFF Proxy** (`/api/lol/*`) → **Flask 3 API Layer** (`app/api/`) → **Service Layer** (`app/services/`) & **ML Engine** (`app/ml/`) → **SQLAlchemy 2 / Alembic** (`app/models.py`) + **Redis / RQ**.

- **Vũ Hải Linh (Backend Core, Security, Review API, Frontend Core — PR `#2`, `#3`, `#4`, `37b8249`):**
  - Hoàn thiện Flask App Factory, mô hình CSDL 6 bảng + Alembic migration (`f7721fed3503`).
  - Triển khai **OAuth 2.0 JWT RS256** (`client_credentials`, `authorization_code`) + **Google OIDC & Ticket Exchange** (tăng cường xác thực Google OAuth trong PR `#4` `b157136`), phân quyền theo scope (`players:read`, `matches:read`, `matches:sync`).
  - Chuẩn hóa lỗi theo **RFC 9457** (`application/problem+json` kèm `traceId`, hoàn thiện error response `37b8249`), structured JSON logging (`X-Trace-Id`, `81a7ea9`), **Idempotency-Key**, **Cursor Pagination** `(game_creation, match_id)`.
  - Xây dựng endpoint `GET /api/v1/matches/{matchId}/review`, bộ kiểm thử Postman và giao diện Next.js 15 + Tailwind CSS (trang tra cứu lịch sử đấu & màn hình Match Review 4 vùng).
- **Đinh Phúc Hưng (Riot Integration, Async Sync, Data Dragon, Crawler, LightGBM ML, QA — PR `#5` `cfcefb7`, `8964e63`):**
  - Hoàn thiện `RiotClient` 14 khu vực + **2-Tier Token Bucket Rate Limiter** phân tách theo host (platform/regional) và tự động xử lý `429 Retry-After`.
  - Hoàn thiện đồng bộ bất đồng bộ `POST /api/v1/players/{puuid}/sync-jobs` (`202 Accepted` + `Location` + cooldown + deduplication) và **Data Dragon Static Catalog** hỗ trợ **Strong `ETag` / `If-None-Match` → `304 Not Modified`** (đồng bộ đủ `173` tướng, `863` trang bị patch `16.23.1`).
  - Chạy **BFS Snowball Crawler** (`flask crawl-matches`): thu thập thành công **`222` trận Ranked Solo thật (`queueId=420`, Thách Đấu `vn2`)** kèm đầy đủ timeline tọa độ (`2.220` participants, `0` lỗi thiếu timeline).
  - Huấn luyện & đóng gói **LightGBM Win Probability + WPA%** (`app/ml/artifacts/win_prob_model.pkl`) với 3 lớp chống rò rỉ nhãn (chia `80/20` theo `match_id`, *Leave-One-Match-Out Bayesian Smoothing*, *Monotonic Constraints*): đạt **`ROC-AUC = 0.8889`**, **`Binary LogLoss = 0.4217`** trên tập Validation độc lập (`44` trận / `1.210` mẫu).
  - Bổ sung BFF server-side JWT fallback (`bff-auth.ts`) cho chế độ `DevLite` offline, cập nhật hướng dẫn Dev/DevLite/Prod trong `README.md` và hoàn thiện 6 ảnh bằng chứng `screenshot/Week 14/`.

### 1.2. API Design Patterns đã áp dụng (có lý do kỹ thuật)
1. **Asynchronous Request-Reply (`202 Accepted` + `Location` + Polling):** Tách tác vụ gọi nhiều vòng Riot API chịu rate limit khỏi request đồng bộ để tránh HTTP timeout.
2. **Idempotency-Key (`Idempotent-Replayed: true`):** Ngăn tạo trùng job đồng bộ khi người dùng click đúp hoặc client tự retry do rớt mạng.
3. **Keyset / Cursor Pagination (`(game_creation, match_id)` base64url):** Tránh trùng/sót bản ghi và giữ truy vấn ổn định khi có trận mới vừa được đồng bộ.
4. **Conditional Caching (`ETag` / `304 Not Modified`):** Giảm băng thông lớn cho catalog Data Dragon ít thay đổi trong suốt 1 bản vá.
5. **BFF Proxy (Next.js `/api/lol/*`):** Giữ `client_secret` và token ở phía server, ẩn cấu trúc backend và chống lộ thông tin xác thực ra trình duyệt.

### 1.3. Trade-offs & Thay đổi so với thiết kế ban đầu
- **Bổ sung `DevLiteConfig` (SQLite + FakeRedis + Thread fallback):** Đánh đổi khả năng mở rộng ngang của Postgres/RQ để đổi lấy khả năng khởi chạy, test và demo dự phòng **100% offline** bằng 1 lệnh.
- **Đóng gói sẵn `app/ml/artifacts/win_prob_model.pkl` (`~215 KB`):** Chấp nhận thêm `~215 KB` vào repo để mọi máy chạy lên có ngay suy luận LightGBM thật mà không phụ thuộc `RIOT_API_KEY` hết hạn sau `24h`.
- **Thêm `monotone_constraints` & `min_child_samples = 60`:** Chặn cây quyết định học vẹt dấu vân tay số thực từng trận, nâng Validation `AUC` từ `0.8555 → 0.8889` và giảm `LogLoss` từ `0.4897 → 0.4217`.

---

## 2. Kết quả Kiểm thử Tự động & Danh sách Lỗi đã sửa

| Hạng mục kiểm thử | Công cụ / Lệnh | Kết quả | Bằng chứng |
| :--- | :--- | :---: | :--- |
| **Unit & Integration Tests (Backend)** | `python -m pytest --cov=app --cov-fail-under=85` | **91 / 91 PASS** (`0` fail) | `screenshot/Week 14/02_pytest_coverage_91_pass.jpg` |
| **Code Coverage toàn gói `app/`** | `pytest-cov` (`2.960` statements) | **`92.80%`** (vượt mốc `85%`) | `screenshot/Week 14/02_pytest_coverage_91_pass.jpg` |
| **OpenAPI 3.0.3 Contract Validation** | `test_openapi_spec.py` (`openapi-spec-validator`) | **4 / 4 PASS** (`100%` routes & schemas khớp) | `tests/unit/test_openapi_spec.py` |
| **Security, Auth & Edge Cases** | `test_security_errors.py`, `test_edge_cases.py`, `test_google_oauth.py` | **59 / 59 PASS** (`400/401/403/404/409/422/429/502`) | `screenshot/Week 14/03_rfc9457_401_error.jpg` |
| **Crawl 222 trận & Train LightGBM** | `flask crawl-matches` & `flask train-win-model` | **`AUC = 0.8889`, `LogLoss = 0.4217`** | `screenshot/Week 14/01_crawl_and_train_lightgbm.jpg` |
| **Frontend TypeScript, Build & UI E2E** | `npm run typecheck`, `npm run build` & UI thực tế | **`0` lỗi**; hiển thị đầy đủ Review & `WPA%` | `screenshot/Week 14/04..06_ui_*.jpg` |

**Danh sách lỗi điển hình đã phát hiện & sửa (Tuần 13–14):**
1. **Ánh xạ sai `participantId` khi tính `WPA%`:** Sửa bằng `resolve_participant_id_map()` ưu tiên ánh xạ theo `puuid` trong timeline.
2. **Nhiễu `probDelta` do vàng farm thụ động giữa 2 sự kiện:** Chuyển sang nội suy đồng thời `before_state` & `after_state` tại đúng `timestampMs` sự kiện.
3. **Cây LightGBM học vẹt theo trận (`min_child_samples = 10 < 28 frames/trận`):** Chuẩn hóa `min_child_samples = 60` + `monotone_constraints`.
4. **Lệnh `clear-demo` giữ lại catalog tĩnh giả 10 tướng (`16.23.1`):** Sửa `app/cli.py` xóa catalog demo và đồng bộ lại đủ `173` tướng thật.
5. **BFF gửi sai `Content-Type` (`form-urlencoded`) & scope tới `/oauth/tokens`:** Sửa `bff-auth.ts` gửi JSON + `BACKEND_OAUTH_SCOPES`, khôi phục tra cứu & Review E2E `200 OK`.
6. **Unit test phụ thuộc `.env` cục bộ (`SECRET_KEY`):** Cô lập bằng `monkeypatch` trong `test_sync_and_timeline_service.py`.

---

## 3. Công việc chưa hoàn thành & Vấn đề cần lưu ý

- **Chưa hoàn thành (lộ trình Tuần 15):**
  - Đóng gói Docker (`Dockerfile` Backend/Frontend & `docker-compose.yml` cho Flask + PostgreSQL 15 + Redis 7 + RQ Worker + Next.js).
  - Kiểm thử tải (Load Testing bằng Locust) và bổ sung hiển thị badge `WPA%` cho cả 10 người chơi + bảng 5 kèo đi đường lên giao diện Match Review.
- **Rủi ro kỹ thuật & Phương án dự phòng:**
  - `RIOT_API_KEY` Development hết hạn sau `24 giờ` → **Dự phòng:** Đã lưu sẵn `222` trận thật, `1.215` hồ sơ người chơi, catalog Data Dragon `16.23.1` và `win_prob_model.pkl` trong `DevLite` để demo **100% offline**; `flask seed-demo` khôi phục nhanh dữ liệu mẫu bất cứ lúc nào.
- **Vấn đề cần giảng viên góp ý:** Ranh giới bảo mật của BFF Proxy giữa chế độ DevLite/Prod và bộ chỉ số cần đo cho giai đoạn kiểm thử tải Tuần 15.

---

## 4. Kế hoạch Tuần 15 & Phân công

| Hạng mục Tuần 15 | Chi tiết triển khai | Phụ trách |
| :--- | :--- | :--- |
| **Đóng gói Docker Compose (`#15`)** | Viết `Dockerfile` (Backend/Frontend) & `docker-compose.yml` (Flask, Postgres 15, Redis 7, RQ Worker, Next.js) | Đinh Phúc Hưng |
| **Load Testing & Hardening** | Chạy Locust đo p95 latency cho endpoints đọc/phân trang/review, tối ưu index CSDL | Vũ Hải Linh |
| **Hoàn thiện UI & Báo cáo cuối kỳ (`#16`)** | Hiển thị bảng 5 kèo đường + badge `WPA%` 10 tướng, hoàn thiện báo cáo & slide bảo vệ | Cả 2 thành viên |

