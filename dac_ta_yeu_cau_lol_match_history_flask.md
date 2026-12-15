# Đặc Tả Yêu Cầu & Thiết Kế API: Hệ Thống Lịch Sử Đấu & Phân Tích LMHT (RiftReview)

> **Mốc thực hiện:** Tuần 12 — Phân tích yêu cầu và Thiết kế API (*Design Review*)  
> **Phạm vi tài liệu:** Project Brief, Resource Model, ERD, Kiến trúc hệ thống & Trade-offs, API Contract (`/api/v1`, RFC 9457, OAuth 2.0 RS256, Idempotency, Cursor Pagination), Pipeline Machine Learning (LightGBM), Chiến lược kiểm thử và Kế hoạch thực hiện Tuần 12–15.

---

## 1. Bài toán, Người dùng (API Consumers) và Phạm vi

### 1.1. Vấn đề thực tế và giá trị dự án
Người chơi Liên Minh Huyền Thoại thường chỉ xem được bảng điểm cuối trận trong client game, nhưng khó trả lời các câu hỏi chuyên sâu kiểu [Coachless Review](https://coachless.gg/review):
- Đội mình đã bắt đầu trận đấu với lợi thế hay bất lợi từ khâu chọn tướng (`initial_win_rate` theo 5 kèo cùng đường)?
- Khoảnh khắc chính xác nào (`MM:SS`) làm xoay chuyển cục diện tỉ lệ thắng (hạ gục, giao tranh, ăn mục tiêu, phá trụ, hay sức mạnh scale tướng theo thời gian)?
- Mỗi người chơi trong 10 người đóng góp bao nhiêu phần trăm tỉ lệ thắng (*Player Impact / WPA%*), và ở từng mốc thời gian họ đang lên trang bị gì, đứng ở vị trí nào trên bản đồ?
- Ngoài ra, Riot Games API áp đặt giới hạn tốc độ rất chặt (`20 req/1s`, `100 req/2 phút` cho Development Key) và tách biệt nhiều cụm định tuyến (`platform` / `account` / `match`), nên không thể gọi trực tiếp từ trình duyệt.

**Giá trị dự án mang lại:** Xây dựng một REST API backend tập trung (Flask + PostgreSQL + Redis + LightGBM) đóng vai trò lớp trung gian an toàn bảo vệ Riot API key, chống quá tải rate limit, lưu trữ và phân tích lịch sử đấu + diễn biến trận đấu theo từng giây phục vụ giao diện web và các dịch vụ phân tích.

### 1.2. API Consumers (Đối tượng sử dụng API)
| API Consumer | Mục đích sử dụng | Cơ chế xác thực |
| :--- | :--- | :--- |
| **Web Frontend (Next.js 15 BFF Proxy)** | Tra cứu hồ sơ Riot ID, xem lịch sử đấu phân trang, kích hoạt đồng bộ trận mới, hiển thị đồ thị Win Probability / Player Impact và bản đồ vị trí 10 tướng theo timestamp | OAuth 2.0 `client_credentials` (JWT RS256 giữ ở server-side BFF, không lộ ra browser) |
| **Internal ML / Data Pipeline** | Bot crawler thu thập trận đấu + timeline từ Riot API và huấn luyện mô hình LightGBM | Chạy nội bộ trong app context / CLI (`flask crawl-matches`, `flask train-win-model`) |
| **QA / Automated Test Harness** | Kiểm thử hợp đồng API (Postman/Newman) và kiểm thử tải (Locust) | OAuth 2.0 `client_credentials` (`demo-client`) |
| **Third-party / Mobile / Discord Bot *(mở rộng)*** | Tra cứu nhanh xếp hạng và thống kê gần đây của người chơi | OAuth 2.0 `client_credentials` với scope giới hạn (`players:read`, `matches:read`) |

### 1.3. Các Use Cases chính (5 Use Cases)
1. **UC-01 — Tra cứu hồ sơ người chơi theo Riot ID:** Consumer gửi `region`, `gameName`, `tagLine` để lấy `puuid`, hạng Đơn/Đôi (`soloTier`, `soloRank`, `soloLp`, winrate) và trạng thái cooldown đồng bộ (`canSync`, `cooldownRemainingSec`).
2. **UC-02 — Đồng bộ bất đồng bộ danh sách trận đấu mới:** Consumer gửi yêu cầu tạo sync job kèm `Idempotency-Key` (UUIDv4). Hệ thống kiểm tra cooldown 120s, chống trùng lặp `match_id` đã lưu, và tải các trận mới từ Riot API qua background worker mà không dính lỗi `429`.
3. **UC-03 — Duyệt lịch sử đấu phân trang & lọc:** Consumer truy vấn lịch sử đấu theo `cursor-based pagination`, lọc theo `queueId` và `championId`, nhận kèm thống kê tổng hợp (`games`, `winRate`, `avgKda`, `avgCsPerMin`).
4. **UC-04 — Phân tích hậu trận chuyên sâu (Coachless Review):** Consumer mở chi tiết 1 trận đấu gồm bảng điểm 10 người, mục tiêu 2 đội, diễn biến Vàng/XP, **tỉ lệ thắng khởi đầu 5 đường**, **đồ thị Win Probability & Player Impact từng giây (`eventTimeline`, `highlights`)**, và **trạng thái túi đồ + vị trí 10 tướng trên minimap**. Hệ thống tự động lazy-fetch timeline từ Riot API ở lần mở đầu tiên.
5. **UC-05 — Tra cứu danh mục tài nguyên tĩnh theo bản vá:** Consumer lấy bản đồ ID → tên + URL ảnh CDN cho tướng, trang bị, ngọc bổ trợ, phép bổ trợ từ Data Dragon (`latest` hoặc patch cụ thể, hỗ trợ `ETag` & `Cache-Control`).

> **Luồng nghiệp vụ trọng tâm để demo (Core E2E Flow):**  
> `POST /oauth/tokens` (lấy JWT) → `GET /regions/vn2/players/Player1/VN2` (lấy `puuid`) → `POST /players/{puuid}/sync-jobs` (tạo job `202` + test idempotency replay + test cooldown `429`) → `GET /players/{puuid}/matches?limit=5` (duyệt cursor trang 1 & 2) → `GET /matches/{matchId}/review` (phân tích hậu trận + LightGBM Win Probability + Minimap snapshot).

### 1.4. Phân định phạm vi MVP và Ngoài phạm vi (Out of Scope)
| Thuộc phạm vi MVP (Triển khai) | Ngoài phạm vi MVP (Out of Scope) |
| :--- | :--- |
| Tra cứu hồ sơ Riot ID (ưu tiên `vn2`, hỗ trợ 14 khu vực Riot) | Đăng ký/đăng nhập tài khoản người dùng cuối (OAuth Authorization Code + PKCE) |
| Đồng bộ trận đấu bất đồng bộ có deduplication, cooldown 120s, `Idempotency-Key` | Theo dõi trận đấu trực tiếp đang diễn ra (*Spectator-V5 Live Game*) |
| Lịch sử đấu phân trang cursor + lọc `queueId`, `championId` | Chế độ Đấu Trường Chân Lý (TFT) hoặc VALORANT |
| Chi tiết hậu trận 10 người + lazy-fetch timeline + lịch sử mua trang bị + vị trí 10 tướng | Phân tích video replay (`.rofl`) hoặc huấn luyện Deep Learning trên khung hình video |
| Mô hình LightGBM dự đoán Win Probability + Player Impact (WPA%) + Crawler Bot | Hệ thống thanh toán, gói hội viên trả phí hoặc mạng xã hội/bình luận |
| REST API chuẩn `/api/v1`, JWT RS256, RFC 9457, OpenAPI/Swagger, pytest, Newman, Locust | Triển khai đa vùng Kubernetes (chỉ dừng ở Docker Compose + DevLite local) |

---

## 2. Resource Model, ERD và Kiến trúc hệ thống

### 2.1. Resource Model & Nguyên tắc đặt tên
Tất cả endpoint tuân thủ nghiêm ngặt chuẩn REST:
- **Versioning bắt buộc:** tiền tố `/api/v1/...`.
- **Danh từ số nhiều, `kebab-case`, không động từ trong URI:** dùng `POST /players/{puuid}/sync-jobs` thay cho `/sync`, dùng `GET /static-catalogs/{patch}` thay cho `/static/{patch}/catalog`.
- **Định danh bất biến:** `puuid` (78 ký tự bất biến của Riot) làm khóa định danh người chơi; `matchId` (`VN2_...`) cho trận đấu; `jobId` (UUID hex) cho tác vụ đồng bộ; `patch` (`16.23.1` hoặc alias `latest`) cho danh mục tĩnh.

```mermaid
erDiagram
    REGION ||--o{ PLAYER : "regions/{region}/players/{gameName}/{tagLine}"
    PLAYER ||--o{ SYNC_JOB : "players/{puuid}/sync-jobs"
    PLAYER ||--o{ MATCH_SUMMARY : "players/{puuid}/matches"
    MATCH ||--|| MATCH_REVIEW : "matches/{matchId}/review"
    STATIC_CATALOG ||--o{ MATCH_REVIEW : "resolves champion/item/rune/spell icons"
    OAUTH_CLIENT ||--o{ ACCESS_TOKEN : "oauth/tokens & oauth/revocations"
    OAUTH_CLIENT ||--o{ SYNC_JOB : "owns (createdBy == sub)"
```

### 2.2. ERD (Chen's Notation) & Lược đồ Cơ sở dữ liệu PostgreSQL (Relational + JSONB Hybrid)

```mermaid
flowchart TB
    %% Strong Entities (Rectangles)
    PLAYER["PLAYER"]
    MATCH["MATCH"]
    STATIC_ASSET["STATIC_ASSET"]

    %% Weak Entity (Double-bordered Rectangle)
    TIMELINE[["MATCH_TIMELINE"]]

    %% Relationships (Diamonds)
    PARTICIPATES{"PARTICIPATES_IN (match_participants)"}
    HAS_TL{{"HAS_TIMELINE"}}
    USES_PATCH{"USES_PATCH"}

    %% Cardinalities
    PLAYER ---|"0..N"| PARTICIPATES
    PARTICIPATES ---|"10 (1..N)"| MATCH
    MATCH ===|"1"| HAS_TL
    HAS_TL ===|"0..1"| TIMELINE
    STATIC_ASSET ---|"1..2 (langs)"| USES_PATCH
    USES_PATCH ---|"0..N"| MATCH

    %% PLAYER Attributes (Ovals)
    P_PK(["puuid [PK]"]) --- PLAYER
    P_REG(["region"]) --- PLAYER
    P_NAME(["game_name"]) --- PLAYER
    P_TAG(["tag_line"]) --- PLAYER
    P_ICON(["profile_icon_id"]) --- PLAYER
    P_LVL(["summoner_level"]) --- PLAYER
    P_RANK(["solo_tier / rank / lp"]) --- PLAYER
    P_WL(["solo_wins / losses"]) --- PLAYER
    P_SYNC(["last_synced_at"]) --- PLAYER

    %% PARTICIPATES_IN (Relationship Attributes -> table match_participants)
    MP_TEAM(["team_id / team_position"]) --- PARTICIPATES
    MP_CHAMP(["champion_id / win"]) --- PARTICIPATES
    MP_KDA(["kills / deaths / assists"]) --- PARTICIPATES
    MP_STATS(["cs_total / gold_earned / damage / vision"]) --- PARTICIPATES
    MP_JSON(["items / runes / spells (JSONB)"]) --- PARTICIPATES
    MP_GC(["game_creation"]) --- PARTICIPATES

    %% MATCH Attributes (Ovals)
    M_PK(["match_id [PK]"]) --- MATCH
    M_REG(["region"]) --- MATCH
    M_Q(["queue_id"]) --- MATCH
    M_GC(["game_creation"]) --- MATCH
    M_DUR(["game_duration"]) --- MATCH
    M_PATCH(["patch_version"]) --- MATCH
    M_WIN(["winning_team_id"]) --- MATCH
    M_TEAMS(["teams_jsonb (JSONB)"]) --- MATCH

    %% MATCH_TIMELINE Attributes (Weak Entity)
    TL_PK(["match_id [PK, FK]"]) --- TIMELINE
    TL_INT(["interval_ms"]) --- TIMELINE
    TL_FR(["frames_jsonb (JSONB)"]) --- TIMELINE
    TL_EV(["events_jsonb (JSONB)"]) --- TIMELINE

    %% STATIC_ASSET Attributes (Ovals)
    SA_PK1(["patch_version [PK]"]) --- STATIC_ASSET
    SA_PK2(["lang [PK]"]) --- STATIC_ASSET
    SA_DATA(["champions / items / runes / spells (JSONB)"]) --- STATIC_ASSET
    SA_SYNC(["synced_at"]) --- STATIC_ASSET

    %% Visual styling for Chen's Notation
    classDef entity fill:#1e293b,stroke:#38bdf8,stroke-width:2px,color:#f8fafc,font-weight:bold
    classDef weak fill:#1e293b,stroke:#f59e0b,stroke-width:3px,color:#fef3c7,font-weight:bold
    classDef rel fill:#0f172a,stroke:#34d399,stroke-width:2px,color:#d1fae5,font-weight:bold
    classDef attr fill:#0b1120,stroke:#64748b,stroke-width:1px,color:#cbd5e1
    classDef pk fill:#0b1120,stroke:#e2c078,stroke-width:2px,color:#fde68a,font-weight:bold

    class PLAYER,MATCH,STATIC_ASSET entity
    class TIMELINE weak
    class PARTICIPATES,HAS_TL,USES_PATCH rel
    class P_REG,P_NAME,P_TAG,P_ICON,P_LVL,P_RANK,P_WL,P_SYNC,MP_TEAM,MP_CHAMP,MP_KDA,MP_STATS,MP_JSON,MP_GC,M_REG,M_Q,M_GC,M_DUR,M_PATCH,M_WIN,M_TEAMS,TL_INT,TL_FR,TL_EV,SA_DATA,SA_SYNC attr
    class P_PK,M_PK,TL_PK,SA_PK1,SA_PK2 pk
```

> **Chú thích ký hiệu Chen's Notation:**
> - **Hình chữ nhật viền đơn** (`PLAYER`, `MATCH`, `STATIC_ASSET`): Thực thể mạnh (*Strong Entity*).
> - **Hình chữ nhật viền đôi** (`MATCH_TIMELINE`): Thực thể yếu (*Weak Entity*), phụ thuộc tồn tại vào `MATCH` (`ON DELETE CASCADE`).
> - **Hình thoi** (`PARTICIPATES_IN`, `HAS_TIMELINE`, `USES_PATCH`): Mối quan hệ (*Relationship*). Quan hệ `N:M` `PARTICIPATES_IN` mang các thuộc tính diễn biến cá nhân nên được ánh xạ thành bảng liên kết `match_participants` (khóa chính ghép `match_id, puuid`).
> - **Hình oval**: Thuộc tính (*Attribute*); thuộc tính khóa chính được đánh dấu `[PK]` (viền vàng).
> - **Soft references (không đặt FK cứng trong DDL):** `match_participants.puuid` không đặt `REFERENCES players(puuid)` vì mỗi trận luôn có 10 người chơi nhưng bảng `players` chỉ lưu những người chơi đã từng được tra cứu/crawl; tương tự `matches.patch_version` (dạng `major.minor`, VD `16.23`) không đặt FK cứng sang `static_assets(patch_version, lang)` (dạng `major.minor.patch`, VD `16.23.1`) để cho phép lazy-fetch catalog độc lập hoặc fallback về alias `latest`.

#### Khác biệt giữa Resource Model và Database Schema
| Khía cạnh | Resource Model (API Layer) | Database Schema (Persistence Layer) | Lý do thiết kế |
| :--- | :--- | :--- | :--- |
| **Composite Resource (`review`)** | 1 resource `GET /matches/{matchId}/review` trả về `teams`, 10 `participants`, `timeline`, và `analytics` (LightGBM) | Tách làm 3 bảng `matches`, `match_participants`, `match_timelines` + file model `win_prob_model.pkl` | Tối ưu truy vấn lọc/phân trang trên `match_participants` và chỉ lazy-fetch `match_timelines` nặng khi cần |
| **Ephemeral Resources (`sync-jobs`, `oauth/tokens`)** | Exposed như REST resources (`/sync-jobs/{jobId}`, `/oauth/tokens`) | Lưu trong **Redis** có TTL (24h cho job/idempotency, TTL theo `exp` cho `jti` bị thu hồi), không tạo bảng Postgres | Giảm tải ghi vào RDBMS, hỗ trợ atomic lock (`SET NX`) và tự động hết hạn |
| **Lookup Alias (`regions/.../players/...`)** | Tra cứu thân thiện theo `region + gameName + tagLine` | Khóa chính là `puuid` (bất biến khi người chơi đổi tên); thêm functional index `idx_players_riotid (region, LOWER(game_name), LOWER(tag_line))` | Bảo toàn lịch sử đấu khi người chơi đổi Riot ID |
| **Denormalization (`game_creation`)** | Không lộ ra cấu trúc bảng nội bộ | Lưu lặp `game_creation` trong `match_participants` kèm composite index `(puuid, game_creation DESC, match_id DESC)` | Phục vụ keyset cursor pagination tốc độ cao không cần sort tạm sau khi join |

#### DDL PostgreSQL chuẩn
```sql
CREATE TABLE players (
    puuid            VARCHAR(78) PRIMARY KEY,
    region           VARCHAR(10) NOT NULL,
    game_name        VARCHAR(64) NOT NULL,
    tag_line         VARCHAR(16) NOT NULL,
    profile_icon_id  INTEGER,
    summoner_level   INTEGER,
    solo_tier        VARCHAR(16),
    solo_rank        VARCHAR(8),
    solo_lp          INTEGER NOT NULL DEFAULT 0,
    solo_wins        INTEGER NOT NULL DEFAULT 0,
    solo_losses      INTEGER NOT NULL DEFAULT 0,
    last_synced_at   TIMESTAMPTZ,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_players_riotid ON players (region, LOWER(game_name), LOWER(tag_line));

CREATE TABLE matches (
    match_id         VARCHAR(32) PRIMARY KEY,
    region           VARCHAR(10) NOT NULL,
    queue_id         INTEGER NOT NULL,
    game_creation    BIGINT NOT NULL,
    game_duration    INTEGER NOT NULL,
    patch_version    VARCHAR(16) NOT NULL,
    winning_team_id  SMALLINT NOT NULL,
    teams_jsonb      JSONB NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE match_participants (
    match_id          VARCHAR(32) NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    puuid             VARCHAR(78) NOT NULL,
    riot_id_name      VARCHAR(64),
    riot_id_tagline   VARCHAR(16),
    team_id           SMALLINT NOT NULL,
    team_position     VARCHAR(16),
    champion_id       INTEGER NOT NULL,
    win               BOOLEAN NOT NULL,
    kills             SMALLINT NOT NULL,
    deaths            SMALLINT NOT NULL,
    assists           SMALLINT NOT NULL,
    cs_total          SMALLINT NOT NULL,
    gold_earned       INTEGER NOT NULL,
    damage_to_champs  INTEGER NOT NULL,
    vision_score      SMALLINT NOT NULL,
    items_jsonb       JSONB NOT NULL,
    runes_jsonb       JSONB NOT NULL,
    spells_jsonb      JSONB NOT NULL,
    game_creation     BIGINT NOT NULL,
    PRIMARY KEY (match_id, puuid)
);
CREATE INDEX idx_mp_puuid_recent   ON match_participants (puuid, game_creation DESC);
CREATE INDEX idx_mp_puuid_champ    ON match_participants (puuid, champion_id);
CREATE INDEX idx_mp_puuid_gc_match ON match_participants (puuid, game_creation DESC, match_id DESC);

CREATE TABLE match_timelines (
    match_id         VARCHAR(32) PRIMARY KEY REFERENCES matches(match_id) ON DELETE CASCADE,
    interval_ms      INTEGER NOT NULL DEFAULT 60000,
    frames_jsonb     JSONB NOT NULL,
    events_jsonb     JSONB NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE static_assets (
    patch_version    VARCHAR(16) NOT NULL,
    lang             VARCHAR(10) NOT NULL DEFAULT 'vi_VN',
    champions_jsonb  JSONB NOT NULL,
    items_jsonb      JSONB NOT NULL,
    runes_jsonb      JSONB NOT NULL,
    spells_jsonb     JSONB NOT NULL,
    synced_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (patch_version, lang)
);
```

### 2.3. Kiến trúc hệ thống, Công nghệ & Trade-offs

```mermaid
flowchart LR
    U["Browser"] --> FE["Next.js 15 + Tailwind<br/>(BFF Proxy /api/lol/*)"]
    FE -->|"Bearer JWT RS256"| API["Flask 3 REST API (/api/v1)<br/>Auth • Idempotency • RFC 9457"]
    API --> SVC["Services<br/>player • sync • review • ddragon"]
    SVC --> ML["ML Engine (LightGBM)<br/>Win Prob • Event Timeline • WPA%"]
    SVC --> RC["RiotClient<br/>Token Bucket + 429 Retry-After"]
    RC --> RIOT["Riot Games API<br/>(platform / asia / sea)"]
    SVC --> DD["Data Dragon CDN"]
    SVC --> DB[("PostgreSQL 15<br/>(hoặc SQLite DevLite)")]
    SVC --> R[("Redis 7<br/>Cache • Cooldown • Idempotency • Jobs")]
    API -->|"enqueue"| Q["RQ Worker / Thread"] --> SVC
    BOT["Crawler Bot<br/>flask crawl-matches"] --> RC
    BOT --> DB
```

#### Ngăn xếp công nghệ
| Thành phần | Công nghệ | Vai trò |
| :--- | :--- | :--- |
| Backend Framework | Python 3.11+, Flask 3.x (Factory + Blueprints) | REST API JSON `/api/v1` |
| ORM & Migration | SQLAlchemy 2.0, Flask-SQLAlchemy, Flask-Migrate (Alembic) | Quản lý schema & truy vấn (`JSONB` trên Postgres, `JSON` fallback trên SQLite) |
| Cơ sở dữ liệu & Bộ đệm | PostgreSQL 15+, Redis 7+, RQ (`fakeredis` ở chế độ `devlite`/`test`) | Lưu dữ liệu bền vững, cache, cooldown, hàng đợi, idempotency, rate limiter |
| Validation & HTTP | Pydantic v2 (`extra="forbid"`), `httpx` | Validate DTO/query allowlist và gọi Riot API / Data Dragon |
| Security | `PyJWT[crypto]` (RS256/ES256), `cryptography` | Xác thực OAuth 2.0 + JWT + revocation |
| Machine Learning | `lightgbm`, `scikit-learn`, `numpy` | Dự đoán tỉ lệ thắng từng phút/từng sự kiện & đóng góp người chơi (WPA%) |
| Frontend | Next.js 15 (App Router, TypeScript), Tailwind CSS | Giao diện tra cứu, đồ thị tương tác 2 chiều & minimap vị trí 10 tướng |
| Kiểm thử | `pytest`, `pytest-cov`, `respx`, Postman/Newman, Locust | Unit, Integration, Contract E2E và Load Testing theo SLO |

#### Phân tích Design Trade-offs (phục vụ thuyết trình Tuần 12)
1. **PostgreSQL Relational + `JSONB` thay vì thuần MongoDB:** Giữ được B-Tree index tốc độ cao cho phân trang keyset và lọc `championId`/`queueId`, đồng thời lưu linh hoạt payload lồng sâu (`frames_jsonb`, `events_jsonb`, `runes_jsonb`) mà không phải tách hàng chục bảng phụ.
2. **Cursor-based (Keyset) Pagination thay vì `OFFSET/LIMIT`:** Lịch sử đấu liên tục chèn trận mới ở đầu; `OFFSET` sẽ gây trùng/sót bản ghi khi sang trang và chậm $O(N)$ ở trang sâu. Cursor Base64-URL ký HMAC trên `(game_creation, match_id)` bảo đảm ổn định và chống giả mạo.
3. **Lazy-fetch Timeline + Cooldown 120s thay vì tải toàn bộ ngay khi đồng bộ:** Mỗi file timeline nặng ~1 MB và tốn thêm 1 request Riot API/trận. Chỉ gọi timeline khi người dùng mở trang chi tiết trận (hoặc khi bot crawl huấn luyện ML) giúp tiết kiệm >50% quota Riot API.
4. **Next.js BFF Proxy + OAuth 2.0 `client_credentials`:** Không lộ `client_secret` hay `RIOT_API_KEY` ra trình duyệt, loại bỏ vấn đề CORS, sẵn sàng chuyển sang IdP bên ngoài qua `JWT_JWKS_URL` ở môi trường Production.
5. **Leave-One-Match-Out cho `initial_win_rate` & Scaling trong LightGBM:** Khi tập dữ liệu còn nhỏ (30–200 trận), tính winrate matchup trên toàn bộ DB sẽ gây *target leakage* (AUC giả 1.0). Trừ kết quả của chính trận đang xét khỏi thống kê giúp mô hình học thật từ diễn biến trận đấu (AUC thực tế ~0.82 trên 30 trận thật).

---

## 3. API Contract & OpenAPI Specification

### 3.1. Danh sách Endpoint (`/api/v1`)
| Method & Path | Scope | Mã trạng thái | Mô tả hành vi |
| :--- | :--- | :--- | :--- |
| `GET /api/v1/health` | Public | `200`, `503` | Kiểm tra trạng thái Flask app, kết nối DB và Redis |
| `POST /api/v1/oauth/tokens` | Client Creds | `200`, `400`, `401`, `404`, `415`, `422` | Cấp JWT RS256 (`grant_type=client_credentials`, bật ở Dev/Test, header `Cache-Control: no-store`) |
| `POST /api/v1/oauth/revocations` | Client Creds | `200`, `400`, `401`, `404`, `415`, `422` | Thu hồi JWT theo `jti` vào Redis (RFC 7009, header `Cache-Control: no-store`) |
| `GET /api/v1/oauth/google/login` | Public | `200`, `302`, `404`, `503` | Bắt đầu Google OAuth (`302` redirect hoặc `?mode=json`, lưu `state`/`nonce` trên Redis) |
| `GET /api/v1/oauth/google/callback` | Public | `200`, `400`, `401`, `404`, `502`, `503` | Đổi `code` lấy Google ID Token, verify JWKS + `nonce`, trả Bearer token (`Cache-Control: no-store`) |
| `GET /api/v1/regions/<region>/players/<gameName>/<tagLine>` | `players:read` | `200`, `400`, `401`, `403`, `404`, `502` | Tra cứu Redis → DB → Riot Account-V1 + Summoner-V4 + League-V4; trả về kèm `canSync`, `cooldownRemainingSec` |
| `POST /api/v1/players/<puuid>/sync-jobs` | `players:sync` | `202`, `400`, `401`, `403`, `404`, `409`, `415`, `422`, `429` | Hỗ trợ `Idempotency-Key` (UUIDv4); kiểm tra cooldown 120s; tạo job đồng bộ trả `202` + header `Location: /api/v1/sync-jobs/<jobId>` |
| `GET /api/v1/sync-jobs/<jobId>` | `players:sync` | `200`, `401`, `403`, `404` | Xem trạng thái job (`queued`/`started`/`finished`/`failed`); kiểm tra object-level ownership (`createdBy == sub`) |
| `GET /api/v1/players/<puuid>/matches` | `matches:read` | `200`, `400`, `401`, `403`, `404` | Danh sách trận phân trang cursor (`limit` 1–50, `cursor`, `queueId`, `championId`, `sort=-gameCreation`), kèm `summary` |
| `GET /api/v1/matches/<matchId>/review` | `matches:read` | `200`, `400`, `401`, `403`, `404`, `502` | Bảng điểm 2 đội + 10 người + `timeline` (lazy-fetch nếu chưa có, gồm `frames`, `keyEvents`, `participantFrames`, `itemEvents`, `killEvents`) + `analytics` (LightGBM) |
| `GET /api/v1/static-catalogs` | `static:read` | `200`, `400`, `401`, `403` | Danh sách các bản vá catalog đã đồng bộ (phân trang cursor HMAC, lọc `lang`, sắp xếp `syncedAt`) |
| `GET /api/v1/static-catalogs/<patch>` | `static:read` | `200`, `304`, `400`, `401`, `403`, `404`, `502` | Bản đồ ID → tên + URL ảnh CDN (`lang=vi_VN`/`en_US`, hỗ trợ `latest`), đặt `Cache-Control: public, max-age=86400` và `ETag` |

### 3.2. Chuẩn Error Response thống nhất (RFC 9457)
Mọi lỗi (`4xx`, `5xx`) được xử lý tập trung tại `app/api/errors.py`, trả về `Content-Type: application/problem+json`, kèm `traceId` (và header `X-Trace-Id`), tuyệt đối không lộ stack trace hay câu SQL:

```json
{
  "type": "https://lol-match-history.local/errors/sync-cooldown-active",
  "title": "Too Many Requests",
  "status": 429,
  "detail": "Vui lòng đợi thêm 85 giây trước khi đồng bộ lại.",
  "instance": "/api/v1/players/demo-puuid/sync-jobs",
  "traceId": "9f86d081884c7d659a2feaa0c55ad015",
  "code": "SYNC_COOLDOWN_ACTIVE",
  "retryAfterSeconds": 85
}
```
- Lỗi validation (`422`) bổ sung mảng `errors: [{"field": "count", "code": "less_than_equal", "message": "..."}]`.
- Lỗi `401` luôn kèm header `WWW-Authenticate: Bearer ...`; lỗi `429` luôn kèm header `Retry-After`.

### 3.3. Pagination, Filtering, Sorting & Idempotency
- **Pagination:** Keyset cursor Base64-URL + chữ ký HMAC trên `{"gc": game_creation, "id": match_id}`. Server truy vấn `limit + 1` dòng để xác định `hasMore`; cursor hỏng/giả mạo trả `400 INVALID_CURSOR`.
- **Filtering & Sorting:** Allowlist nghiêm ngặt qua Pydantic (`extra="forbid"`): `limit` (1–50, mặc định 20), `cursor`, `queueId`, `championId`, `sort` (`-gameCreation`). Tham số lạ trả `400 UNSUPPORTED_QUERY_PARAMETER`.
- **Idempotency & Ràng buộc tạo Sync Job (`POST /players/<puuid>/sync-jobs`):**
  - Header `Idempotency-Key: <uuid-v4>` (sai định dạng → `400`).
  - Lưu `(scope, key) -> {state, requestHash, status, body, headers}` trên Redis (TTL 24h).
  - Đang chạy đồng thời → `409 Conflict`; trùng key & cùng payload → replay `202` gốc kèm `Idempotent-Replayed: true`; trùng key nhưng khác payload → `422 IDEMPOTENCY_KEY_REUSED`.
  - Ràng buộc nghiệp vụ: nếu truyền `region` trong body thì phải khớp với `player.region` trong DB (lệch khu vực → `422 REGION_MISMATCH`); `count` trong khoảng `1..100`; và khóa cooldown `120s` theo từng `puuid` (vi phạm → `429 SYNC_COOLDOWN_ACTIVE` kèm `Retry-After`).

### 3.4. Authentication, Authorization & Versioning
- **Authentication:** `Authorization: Bearer <JWT>` (từ chối token gửi qua query string `401 TOKEN_IN_QUERY_FORBIDDEN`).
- **JWT Verification:** Allowlist thuật toán bất đối xứng `["RS256", "ES256"]` (từ chối `alg: none`), bắt buộc đủ claims `exp`, `nbf`, `iat`, `iss`, `aud`, `sub`, `jti`, và kiểm tra danh sách `jti` bị thu hồi trên Redis.
- **Authorization:** Kiểm tra OAuth scope (`players:read`, `players:sync`, `matches:read`, `static:read`, thiếu trả `403 INSUFFICIENT_SCOPE`) và object-level authorization trên `sync-jobs` (client khác gọi trả `404`).
- **Versioning Policy:** Mọi breaking change tăng major version `/api/v2`; endpoint cũ gắn header `Deprecation` & `Sunset` (RFC 8594).

### 3.5. Hợp đồng JSON mẫu

**`GET /api/v1/players/<puuid>/matches?limit=5`**
```json
{
  "data": [
    {
      "matchId": "VN2_492817269",
      "queueId": 420,
      "gameCreation": 1763732400000,
      "gameDuration": 2475,
      "patch": "16.23",
      "player": {
        "puuid": "demo-puuid",
        "championId": 157,
        "teamPosition": "MIDDLE",
        "win": true,
        "kills": 9,
        "deaths": 3,
        "assists": 7,
        "kda": 5.33,
        "csTotal": 248,
        "csPerMin": 8.08,
        "items": [3153, 3031, 6673, 3006, 3026, 0, 3363],
        "spells": [4, 14],
        "keystoneId": 8008
      },
      "participants": [
        { "puuid": "demo-puuid", "teamId": 100, "championId": 157, "teamPosition": "MIDDLE", "riotId": "Player1#VN2" }
      ]
    }
  ],
  "summary": {
    "games": 10,
    "wins": 5,
    "losses": 5,
    "winRate": 50.0,
    "avgKda": 4.82,
    "avgCsPerMin": 7.64
  },
  "pagination": {
    "limit": 5,
    "nextCursor": "eyJnYyI6MTc2MzcxODAwMDAwMCwiaWQiOiJWTjJfNDkyODE3MjY1In0.rF6jdO9rBPUXesvB",
    "hasMore": true
  }
}
```

**`GET /api/v1/matches/<matchId>/review?focusPuuid=<puuid>`**
```json
{
  "matchId": "VN2_1646226052",
  "region": "vn2",
  "queueId": 420,
  "gameDuration": 1725,
  "patch": "16.23",
  "teams": [
    { "teamId": 100, "win": true, "kills": 30, "barons": 1, "dragons": 3, "towers": 8 },
    { "teamId": 200, "win": false, "kills": 19, "barons": 0, "dragons": 1, "towers": 3 }
  ],
  "participants": [],
  "timeline": {
    "intervalMs": 60000,
    "frames": [{ "minute": 10, "blueGoldDiff": 850, "blueXpDiff": 420 }],
    "keyEvents": [{ "timestampMs": 912000, "type": "ELITE_MONSTER_KILL", "monsterType": "RIFTHERALD", "killerTeamId": 100 }],
    "participantFrames": [{ "minute": 10, "timestampMs": 600000, "participants": { "1": { "gold": 3500, "level": 9, "cs": 92, "x": 2400, "y": 12200 } } }],
    "itemEvents": [{ "timestampMs": 310000, "type": "ITEM_PURCHASED", "participantId": 3, "itemId": 3006 }],
    "killEvents": [{ "timestampMs": 622000, "killerId": 3, "victimId": 8, "assistingParticipantIds": [2], "position": { "x": 7400, "y": 7500 } }]
  },
  "analytics": {
    "modelSource": "lightgbm",
    "initialBlueWinRate": 51.8,
    "laneMatchups": [{ "position": "MIDDLE", "blueChampionId": 157, "redChampionId": 103, "blueWinRate": 53.2, "games": 14 }],
    "winProbabilityFrames": [{ "minute": 10, "blueWinProb": 62.4, "focusWinProb": 62.4, "focusImpactDelta": 3.1, "focusImpactCumulative": 8.4 }],
    "eventTimeline": [{ "id": "pt-14-622000", "timestampMs": 622000, "kind": "CHAMPION_KILL", "focusWinProb": 64.1, "probDelta": 4.2, "killerChampionId": 157, "victimChampionId": 103, "assistChampionIds": [64] }],
    "highlights": [{ "pointId": "pt-14-622000", "timestampMs": 622000, "kind": "CHAMPION_KILL", "label": "Kill Trade", "probDelta": 4.2 }],
    "playerContributions": [{ "puuid": "demo-puuid", "teamId": 100, "totalImpact": 18.4, "combatImpact": 9.2, "objectiveImpact": 4.1, "laningImpact": 5.1 }]
  }
}
```

---

## 4. Tích hợp Riot API, Data Dragon & Pipeline Machine Learning

### 4.1. Quy tắc định tuyến Riot API (Platform vs. Regional Routing)
| Mã khu vực | Platform Host (`summoner-v4`, `league-v4`) | Account Host (`account-v1`) | Match Host (`match-v5`) |
| :--- | :--- | :--- | :--- |
| `vn2`, `sg2`, `tw2`, `oc1` | `{region}.api.riotgames.com` | `asia.api.riotgames.com` | `sea.api.riotgames.com` |
| `kr`, `jp1` | `{region}.api.riotgames.com` | `asia.api.riotgames.com` | `asia.api.riotgames.com` |
| `euw1`, `eun1`, `tr1`, `ru` | `{region}.api.riotgames.com` | `europe.api.riotgames.com` | `europe.api.riotgames.com` |
| `na1`, `br1`, `la1`, `la2` | `{region}.api.riotgames.com` | `americas.api.riotgames.com` | `americas.api.riotgames.com` |

> **Lưu ý:** `account-v1` không có cụm `sea`, nên `vn2` bắt buộc định tuyến `account-v1` sang `asia.api.riotgames.com`, còn `match-v5` sang `sea.api.riotgames.com`.

### 4.2. Pipeline Machine Learning (LightGBM)
1. **Crawler Bot (`flask crawl-matches`)**: Lấy seed từ `GET /lol/league/v4/{master|grandmaster|challenger}leagues/by-queue/RANKED_SOLO_5x5` (hoặc `--seed "Name#TAG"`), duyệt BFS snowball qua `participants`, bỏ remake (`< 10 phút`), lưu `matches` + 10 `match_participants` + `match_timelines` (gồm toạ độ `position (x, y)` từng phút và `ITEM_DESTROYED`).
2. **Feature Engineering (`app/ml/stats_store.py`, `app/ml/features.py`)**:
   - `initial_win_rate`: trung bình tỉ lệ thắng Bayesian-smoothed của 5 cặp matchup cùng đường (`TOP`, `JUNGLE`, `MIDDLE`, `BOTTOM`, `UTILITY`).
   - `blue_time_wr_diff` & `blue_scaling_diff`: đường cong tỉ lệ thắng theo 3 pha (`early < 25m`, `mid 25–32m`, `late >= 33m`) giúp mô hình phản ánh sức mạnh scale của tướng theo thời gian kể cả khi không có sự kiện lớn.
   - Chênh lệch trạng thái (`gold`, `xp`, `cs`, `level`, `gold/min`, `xp/min`) và tích luỹ sự kiện (`kills`, `barons`, `dragons`, `heralds`, `grubs`, `towers`, `inhibitors`).
3. **Huấn luyện & Suy luận (`flask train-win-model`, `app/ml/model.py`)**: Chia train/val theo `match_id`, dùng Leave-One-Match-Out cho thống kê matchup/scaling, lưu model tại `instance/ml/win_prob_model.pkl`, nội suy `eventTimeline` chính xác đến từng giây (`MM:SS`) và phân bổ đóng góp người chơi (Combat / Objective / Laning).

---

## 5. Chiến lược Kiểm thử Tự động

| Tầng kiểm thử | Công cụ & Lệnh chạy | Tiêu chí nghiệm thu |
| :--- | :--- | :--- |
| **Unit & Integration** | `pytest --cov=app --cov-fail-under=85` (mock HTTP bằng `respx`, SQLite in-memory + `fakeredis`) | **100% tests pass**, độ phủ `>= 85%` trên `app/services/` và `app/api/`. Bao gồm: routing, RiotClient 429/retry/token-bucket, DDragon, Review/Timeline, Auth JWT/revocation/scope/BOLA, RFC 9457, Idempotency-Key, Cursor pagination, Crawler & LightGBM |
| **API Contract E2E** | Postman Collection v2.1 + Newman (`bash scripts/run_newman.sh`) trên server đã `flask seed-demo` | **11/11 requests, 21/21 assertions pass** (exit code `0`), xuất JUnit report tại `reports/newman/junit-report.xml` |
| **Load Testing** | Locust headless (`locust -f tests/load/locustfile.py --headless -u 20 -r 5 -t 15s`) với tỷ lệ ~80% đọc / 20% ghi | **SLO**: `error_rate < 1%`, `p95 < 300ms`, `p99 < 800ms` (exit code `0`) |
| **Frontend Build** | `cd frontend && npm run build` | Biên dịch Next.js + TypeScript strict 0 lỗi |

---

## 6. Kế hoạch thực hiện (Tuần 12–15), Phân công & Quản lý rủi ro

### 6.1. Lộ trình theo tuần
| Tuần | Mục tiêu chính | Sản phẩm bàn giao & Bằng chứng |
| :--- | :--- | :--- |
| **Tuần 12 *(Hiện tại)*** | Phân tích yêu cầu, thiết kế Resource Model, ERD, kiến trúc, OpenAPI/Swagger, khởi tạo Repo & Backlog | Tài liệu đặc tả (Project Brief + Thiết kế), `openapi.yaml` + Swagger UI, Git repo + `README.md`, slide 6–8 trang, Demo tối thiểu 3 API operations |
| **Tuần 13** | Hoàn thiện Backend Core (Models, Alembic Migrations, RiotClient + Token Bucket, DDragon, Auth RS256, RFC 9457, Idempotency, Cursor Pagination) | PR/Commit code backend, DDL Postgres, `pytest` pass >= 85% coverage |
| **Tuần 14** | Hoàn thiện ML Pipeline (Crawler Bot thu thập 200+ trận thật, huấn luyện LightGBM) & Frontend Next.js + Tailwind (đồ thị Win Probability tương tác + Minimap vị trí 10 tướng) | Log crawl data + metrics LightGBM (AUC/LogLoss), màn hình giao diện thực tế chạy E2E |
| **Tuần 15** | Kiểm thử toàn diện (Newman E2E, Locust Load Test đạt SLO), hoàn thiện tài liệu & chuẩn bị bảo vệ cuối kỳ | Báo cáo JUnit Newman, CSV/SLO Locust, bản demo hoàn chỉnh trên Docker Compose / DevLite |

### 6.2. Cơ cấu phân công & Backlog đề xuất (Nhóm 2 thành viên)
| Thành viên & Vai trò | Hạng mục phụ trách | Backlog / Issues chính |
| :--- | :--- | :--- |
| **Vũ Hải Linh — Backend Core, Security & QA/Testing** | Flask Factory, SQLAlchemy Models & Alembic, OAuth 2.0/JWT RS256, RFC 9457, Idempotency-Key, Cursor Pagination, OpenAPI/Swagger, Next.js BFF + History UI, Newman & Locust | `#01`, `#02`, `#04`, `#05`, `#08`, `#11`, `#13`, `#14`, `#16` |
| **Đinh Phúc Hưng — Riot Integration, ML Pipeline & Frontend** | Project Brief & `seed-demo`, Routing & `RiotClient` Token Bucket + 429, Async Sync + RQ/Thread, Data Dragon, Crawler Bot, Feature Engineering (LOMO) + LightGBM/WPA%, Match Review UI & Docker/DevLite | `#03`, `#06`, `#07`, `#08`, `#09`, `#10`, `#12`, `#15`, `#16` |

### 6.3. Rủi ro dự kiến và phương án xử lý
| Rủi ro | Tác động | Phương án xử lý |
| :--- | :--- | :--- |
| **Riot Development API Key hết hạn sau 24 giờ** | Mọi request gọi Riot API trả `401/403` | Cung cấp chế độ offline `flask seed-demo` để chạy demo/Newman/Locust không phụ thuộc Riot key; tách riêng biến `RIOT_API_KEY` trong `.env` để thay mới trong 10 giây |
| **Dính lỗi `429 Too Many Requests` khi đồng bộ/crawl** | Gián đoạn đồng bộ hoặc bị chặn tạm thời | Áp dụng Token Bucket 2 tầng trên Redis, đọc header `Retry-After` có giới hạn retry, cooldown 120s/người chơi và deduplication `match_id` |
| **Target leakage khi tập dữ liệu huấn luyện ML nhỏ** | LightGBM overfit `initial_win_rate`, đường tỉ lệ thắng nhảy cực đoan | Tách train/val theo `match_id`, áp dụng Leave-One-Match-Out cho thống kê matchup/scaling và regularization (`max_depth=4`, `reg_lambda=5.0`) |
| **Máy phát triển/chấm bài không cài Docker/PostgreSQL/Redis** | Không khởi chạy được hệ thống khi chấm demo | Hỗ trợ song song `DevConfig` (Docker Postgres+Redis+RQ) và `DevLiteConfig` (SQLite + `fakeredis` + background thread) dùng chung 1 codebase |
| **Lộ bí mật (API key / OAuth secret) hoặc lỗi CORS ở Frontend** | Mất an toàn bảo mật hoặc trình duyệt chặn API | Dùng Next.js BFF Proxy (`/api/lol/*`) quản lý JWT ở server-side; tuyệt đối không trả/log `RIOT_API_KEY` |

### 6.4. Checklist Sản phẩm nộp & Demo Tuần 12
- [ ] **Project brief & Thiết kế**: Đầy đủ bài toán, consumers, 5 use cases, MVP scope, Resource Model, ERD, giải thích khác biệt Resource vs DB Schema, Architecture Diagram & Trade-offs (tài liệu này).
- [ ] **API Contract**: `openapi.yaml` + hiển thị trực tiếp trên Swagger UI (hoặc mock server).
- [ ] **Quản lý dự án**: Git repository, `README.md`, bảng phân công thành viên & backlog Tuần 12–15.
- [ ] **Thuyết trình & Demo**: 6–8 slide tập trung vào thiết kế & trade-offs; demo trực tiếp tối thiểu 3 API operations (`POST /oauth/tokens`, `GET /regions/{region}/players/{gameName}/{tagLine}`, `POST /players/{puuid}/sync-jobs`, `GET /players/{puuid}/matches`, `GET /matches/{matchId}/review`) kèm các trường hợp lỗi RFC 9457 (`401`, `422`, `429`).

---

## 7. Nguồn tham khảo

1. [Riot Developer Portal — APIs Reference](https://developer.riotgames.com/apis)
2. [Riot Developer Portal — League of Legends & Data Dragon Docs](https://developer.riotgames.com/docs/lol)
3. [Riot Developer Portal — Rate Limiting & API Key Security](https://developer.riotgames.com/docs/portal)
4. [DarkIntaqt — Platforms, Regions and How to Route Riot API Requests](https://darkintaqt.com/blog/routing)
5. [RFC 9457 — Problem Details for HTTP APIs](https://www.rfc-editor.org/rfc/rfc9457)
6. [RFC 6749 — The OAuth 2.0 Authorization Framework](https://www.rfc-editor.org/rfc/rfc6749) & [RFC 7009 — Token Revocation](https://www.rfc-editor.org/rfc/rfc7009)
7. [Coachless — League of Legends Review Tool](https://coachless.gg/review)
