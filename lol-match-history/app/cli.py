"""Flask CLI commands (including `flask seed-demo` for offline demo & testing)."""
from __future__ import annotations

from datetime import datetime, timezone

import click
from flask import Flask

from .extensions import db
from .models import Match, MatchParticipant, MatchTimeline, Player, StaticAsset

DEMO_PUUID = "demo-puuid-player1-vn2-00000000000000000000000000000000000000000001"

_ROLES = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
_BLUE_CHAMPS = (266, 64, 157, 222, 412)
_RED_CHAMPS = (122, 121, 103, 51, 89)
_PLAYER_MAIN_CHAMPS = (157, 266, 64, 222, 412)

_DDRAGON_CDN = "https://ddragon.leagueoflegends.com/cdn/16.23.1/img"


def _build_static_catalog_payload(lang: str) -> dict[str, dict]:
    is_vi = lang == "vi_VN"
    champions = {
        "64": {
            "id": 64,
            "alias": "LeeSin",
            "name": "Lee Sin",
            "title": "Thầy Tu Mù" if is_vi else "the Blind Monk",
            "imageUrl": f"{_DDRAGON_CDN}/champion/LeeSin.png",
        },
        "103": {
            "id": 103,
            "alias": "Ahri",
            "name": "Ahri",
            "title": "Hồ Ly Chín Đuôi" if is_vi else "the Nine-Tailed Fox",
            "imageUrl": f"{_DDRAGON_CDN}/champion/Ahri.png",
        },
        "157": {
            "id": 157,
            "alias": "Yasuo",
            "name": "Yasuo",
            "title": "Kẻ Bất Dung Thứ" if is_vi else "the Unforgiven",
            "imageUrl": f"{_DDRAGON_CDN}/champion/Yasuo.png",
        },
        "222": {
            "id": 222,
            "alias": "Jinx",
            "name": "Jinx",
            "title": "Khẩu Pháo Nổi Loạn" if is_vi else "the Loose Cannon",
            "imageUrl": f"{_DDRAGON_CDN}/champion/Jinx.png",
        },
        "266": {
            "id": 266,
            "alias": "Aatrox",
            "name": "Aatrox",
            "title": "Quỷ Kiếm Darkin" if is_vi else "the Darkin Blade",
            "imageUrl": f"{_DDRAGON_CDN}/champion/Aatrox.png",
        },
        "412": {
            "id": 412,
            "alias": "Thresh",
            "name": "Thresh",
            "title": "Cai Ngục Xiềng Xích" if is_vi else "the Chain Warden",
            "imageUrl": f"{_DDRAGON_CDN}/champion/Thresh.png",
        },
        "51": {
            "id": 51,
            "alias": "Caitlyn",
            "name": "Caitlyn",
            "title": "Cảnh Sát Trưởng Piltover" if is_vi else "the Sheriff of Piltover",
            "imageUrl": f"{_DDRAGON_CDN}/champion/Caitlyn.png",
        },
        "89": {
            "id": 89,
            "alias": "Leona",
            "name": "Leona",
            "title": "Bình Minh Rực Rỡ" if is_vi else "the Radiant Dawn",
            "imageUrl": f"{_DDRAGON_CDN}/champion/Leona.png",
        },
        "121": {
            "id": 121,
            "alias": "Khazix",
            "name": "Kha'Zix",
            "title": "Sát Thủ Hư Không" if is_vi else "the Voidreaver",
            "imageUrl": f"{_DDRAGON_CDN}/champion/Khazix.png",
        },
        "122": {
            "id": 122,
            "alias": "Darius",
            "name": "Darius",
            "title": "Đại Tướng Noxus" if is_vi else "the Hand of Noxus",
            "imageUrl": f"{_DDRAGON_CDN}/champion/Darius.png",
        },
    }
    items = {
        "3006": {
            "id": 3006,
            "name": "Giày Cuồng Nộ" if is_vi else "Berserker's Greaves",
            "gold": 1100,
            "imageUrl": f"{_DDRAGON_CDN}/item/3006.png",
        },
        "3020": {
            "id": 3020,
            "name": "Giày Pháp Sư" if is_vi else "Sorcerer's Shoes",
            "gold": 1100,
            "imageUrl": f"{_DDRAGON_CDN}/item/3020.png",
        },
        "3026": {
            "id": 3026,
            "name": "Giáp Thiên Thần" if is_vi else "Guardian Angel",
            "gold": 3200,
            "imageUrl": f"{_DDRAGON_CDN}/item/3026.png",
        },
        "3031": {
            "id": 3031,
            "name": "Vô Cực Kiếm" if is_vi else "Infinity Edge",
            "gold": 3600,
            "imageUrl": f"{_DDRAGON_CDN}/item/3031.png",
        },
        "3089": {
            "id": 3089,
            "name": "Mũ Phù Thủy Rabadon" if is_vi else "Rabadon's Deathcap",
            "gold": 3600,
            "imageUrl": f"{_DDRAGON_CDN}/item/3089.png",
        },
        "3153": {
            "id": 3153,
            "name": "Gươm Của Vua Vô Danh" if is_vi else "Blade of the Ruined King",
            "gold": 3200,
            "imageUrl": f"{_DDRAGON_CDN}/item/3153.png",
        },
        "6655": {
            "id": 6655,
            "name": "Súng Lục Luden" if is_vi else "Luden's Companion",
            "gold": 2850,
            "imageUrl": f"{_DDRAGON_CDN}/item/6655.png",
        },
        "6673": {
            "id": 6673,
            "name": "Nỏ Tử Thủ" if is_vi else "Immortal Shieldbow",
            "gold": 3000,
            "imageUrl": f"{_DDRAGON_CDN}/item/6673.png",
        },
        "3363": {
            "id": 3363,
            "name": "Thấu Kính Biến Đổi" if is_vi else "Farsight Alteration",
            "gold": 0,
            "imageUrl": f"{_DDRAGON_CDN}/item/3363.png",
        },
    }
    runes = {
        "8000": {
            "id": 8000,
            "name": "Chuẩn Xác" if is_vi else "Precision",
            "type": "style",
            "styleId": 8000,
            "imageUrl": "https://ddragon.leagueoflegends.com/cdn/img/perk-images/Styles/7201_Precision.png",
        },
        "8008": {
            "id": 8008,
            "name": "Nhịp Độ Chết Người" if is_vi else "Lethal Tempo",
            "type": "keystone",
            "styleId": 8000,
            "imageUrl": "https://ddragon.leagueoflegends.com/cdn/img/perk-images/Styles/Precision/LethalTempo/LethalTempoTemp.png",
        },
        "8010": {
            "id": 8010,
            "name": "Chinh Phục" if is_vi else "Conqueror",
            "type": "keystone",
            "styleId": 8000,
            "imageUrl": "https://ddragon.leagueoflegends.com/cdn/img/perk-images/Styles/Precision/Conqueror/Conqueror.png",
        },
        "8100": {
            "id": 8100,
            "name": "Áp Đảo" if is_vi else "Domination",
            "type": "style",
            "styleId": 8100,
            "imageUrl": "https://ddragon.leagueoflegends.com/cdn/img/perk-images/Styles/7200_Domination.png",
        },
        "8112": {
            "id": 8112,
            "name": "Sốc Điện" if is_vi else "Electrocute",
            "type": "keystone",
            "styleId": 8100,
            "imageUrl": "https://ddragon.leagueoflegends.com/cdn/img/perk-images/Styles/Domination/Electrocute/Electrocute.png",
        },
    }
    spells = {
        "4": {
            "id": 4,
            "alias": "SummonerFlash",
            "name": "Tốc Biến" if is_vi else "Flash",
            "imageUrl": f"{_DDRAGON_CDN}/spell/SummonerFlash.png",
        },
        "11": {
            "id": 11,
            "alias": "SummonerSmite",
            "name": "Trừng Phạt" if is_vi else "Smite",
            "imageUrl": f"{_DDRAGON_CDN}/spell/SummonerSmite.png",
        },
        "12": {
            "id": 12,
            "alias": "SummonerTeleport",
            "name": "Dịch Chuyển" if is_vi else "Teleport",
            "imageUrl": f"{_DDRAGON_CDN}/spell/SummonerTeleport.png",
        },
        "14": {
            "id": 14,
            "alias": "SummonerDot",
            "name": "Thiêu Đốt" if is_vi else "Ignite",
            "imageUrl": f"{_DDRAGON_CDN}/spell/SummonerDot.png",
        },
    }
    return {
        "champions": champions,
        "items": items,
        "runes": runes,
        "spells": spells,
    }


def _build_demo_timeline(duration_sec: int, blue_win: bool) -> tuple[list[dict], list[dict]]:
    max_min = max(15, duration_sec // 60)
    frames: list[dict] = []
    for minute in range(0, max_min + 1):
        sign = 1 if blue_win else -1
        blue_gold = 2500 + minute * 1850 + sign * minute * 90
        red_gold = 2500 + minute * 1850 - sign * minute * 90
        blue_xp = 1400 + minute * 2100 + sign * minute * 65
        red_xp = 1400 + minute * 2100 - sign * minute * 65
        p_frames: dict[str, dict] = {}
        for pid in range(1, 11):
            is_blue = pid <= 5
            lane_idx = (pid - 1) % 5
            base_x = 2200 + lane_idx * 2400 + (0 if is_blue else 1400)
            base_y = 12000 - lane_idx * 2100 + (0 if is_blue else 1100)
            p_frames[str(pid)] = {
                "gold": 500 + minute * (410 if (is_blue == blue_win) else 370),
                "level": min(18, 1 + (minute * 17) // max_min),
                "cs": minute * (7 if lane_idx != 4 else 1),
                "x": max(500, min(14500, base_x)),
                "y": max(500, min(14500, base_y)),
            }
        frames.append(
            {
                "minute": minute,
                "timestampMs": minute * 60000,
                "blueGold": blue_gold,
                "redGold": red_gold,
                "blueGoldDiff": blue_gold - red_gold,
                "blueXp": blue_xp,
                "redXp": red_xp,
                "blueXpDiff": blue_xp - red_xp,
                "participants": p_frames,
            }
        )

    events = [
        {
            "timestampMs": 310000,
            "type": "ITEM_PURCHASED",
            "participantId": 3,
            "itemId": 3006,
        },
        {
            "timestampMs": 622000,
            "type": "CHAMPION_KILL",
            "killerId": 3 if blue_win else 8,
            "victimId": 8 if blue_win else 3,
            "assistingParticipantIds": [2] if blue_win else [7],
            "position": {"x": 7400, "y": 7500},
        },
        {
            "timestampMs": 912000,
            "type": "ELITE_MONSTER_KILL",
            "monsterType": "DRAGON",
            "killerTeamId": 100 if blue_win else 200,
            "killerId": 2 if blue_win else 7,
            "position": {"x": 9866, "y": 4414},
        },
        {
            "timestampMs": 1240000,
            "type": "BUILDING_KILL",
            "buildingType": "TOWER_BUILDING",
            "laneType": "MID_LANE",
            "teamId": 200 if blue_win else 100,
            "killerId": 3 if blue_win else 8,
            "position": {"x": 8955, "y": 8510},
        },
    ]
    return frames, events


def seed_demo_data() -> dict[str, int]:
    """Idempotently seed demo Player, 10 Matches, 100 Participants, 10 Timelines, and 2 StaticAssets."""
    db.create_all()
    now = datetime.now(timezone.utc)

    player = Player(
        puuid=DEMO_PUUID,
        region="vn2",
        game_name="Player1",
        tag_line="VN2",
        profile_icon_id=588,
        summoner_level=240,
        solo_tier="EMERALD",
        solo_rank="II",
        solo_lp=64,
        solo_wins=42,
        solo_losses=38,
        last_synced_at=now,
    )
    db.session.merge(player)

    base_ts = 1763700000000
    match_count = 10
    participant_count = 0
    timeline_count = 0

    for i in range(match_count):
        match_id = f"VN2_492817{260 + i}"
        game_creation = base_ts + i * 3_600_000
        duration = 1620 + i * 95
        blue_win = i % 2 == 0
        queue_id = 420 if i < 8 else 440

        teams_jsonb = [
            {
                "teamId": 100,
                "win": blue_win,
                "kills": 28 if blue_win else 18,
                "barons": 1 if blue_win else 0,
                "dragons": 3 if blue_win else 1,
                "heralds": 1 if blue_win else 0,
                "voidGrubs": 3,
                "towers": 8 if blue_win else 3,
                "inhibitors": 1 if blue_win else 0,
                "bans": [238, 105, 53, 81, 145],
            },
            {
                "teamId": 200,
                "win": not blue_win,
                "kills": 18 if blue_win else 28,
                "barons": 0 if blue_win else 1,
                "dragons": 1 if blue_win else 3,
                "heralds": 0 if blue_win else 1,
                "voidGrubs": 3,
                "towers": 3 if blue_win else 8,
                "inhibitors": 0 if blue_win else 1,
                "bans": [157, 777, 11, 22, 412],
            },
        ]

        db.session.merge(
            Match(
                match_id=match_id,
                region="vn2",
                queue_id=queue_id,
                game_creation=game_creation,
                game_duration=duration,
                patch_version="16.23",
                winning_team_id=100 if blue_win else 200,
                teams_jsonb=teams_jsonb,
            )
        )

        # 5 blue participants (team 100) + 5 red participants (team 200)
        for idx, role in enumerate(_ROLES):
            # Blue side
            if role == "MIDDLE":
                b_puuid = DEMO_PUUID
                b_name = "Player1"
                b_champ = _PLAYER_MAIN_CHAMPS[i % len(_PLAYER_MAIN_CHAMPS)]
                b_kills = 8 + (i % 5)
                b_deaths = 2 + (i % 3)
                b_assists = 6 + (i % 4)
                b_cs = 210 + i * 8
                b_gold = 12400 + i * 320
                b_dmg = 24500 + i * 900
            else:
                b_puuid = f"demo-blue-{role.lower()}-{i:02d}"
                b_name = f"Blue{role.title()}"
                b_champ = _BLUE_CHAMPS[idx]
                b_kills = 4 + idx
                b_deaths = 3 + (idx % 2)
                b_assists = 7 + idx
                b_cs = 180 if role != "UTILITY" else 34
                b_gold = 10900 + idx * 250
                b_dmg = 17500 + idx * 700

            db.session.merge(
                MatchParticipant(
                    match_id=match_id,
                    puuid=b_puuid,
                    riot_id_name=b_name,
                    riot_id_tagline="VN2",
                    team_id=100,
                    team_position=role,
                    champion_id=b_champ,
                    win=blue_win,
                    kills=b_kills,
                    deaths=b_deaths,
                    assists=b_assists,
                    cs_total=b_cs,
                    gold_earned=b_gold,
                    damage_to_champs=b_dmg,
                    vision_score=20 + idx * 3,
                    items_jsonb=[3153, 3031, 6673, 3006, 3026, 0, 3363],
                    runes_jsonb={"keystoneId": 8008 if role in {"MIDDLE", "BOTTOM"} else 8010},
                    spells_jsonb=[4, 11 if role == "JUNGLE" else 14],
                    game_creation=game_creation,
                )
            )
            participant_count += 1

            # Red side
            r_puuid = f"demo-red-{role.lower()}-{i:02d}"
            db.session.merge(
                MatchParticipant(
                    match_id=match_id,
                    puuid=r_puuid,
                    riot_id_name=f"Red{role.title()}",
                    riot_id_tagline="VN2",
                    team_id=200,
                    team_position=role,
                    champion_id=_RED_CHAMPS[idx],
                    win=not blue_win,
                    kills=4 + (idx % 3),
                    deaths=5 + (idx % 2),
                    assists=5 + idx,
                    cs_total=175 if role != "UTILITY" else 30,
                    gold_earned=10400 + idx * 200,
                    damage_to_champs=16800 + idx * 600,
                    vision_score=18 + idx * 2,
                    items_jsonb=[6655, 3020, 3089, 0, 0, 0, 3363],
                    runes_jsonb={"styles": [{"selections": [{"perk": 8112}]}]},
                    spells_jsonb=[4, 11 if role == "JUNGLE" else 12],
                    game_creation=game_creation,
                )
            )
            participant_count += 1

        frames, events = _build_demo_timeline(duration, blue_win)
        db.session.merge(
            MatchTimeline(
                match_id=match_id,
                interval_ms=60000,
                frames_jsonb=frames,
                events_jsonb=events,
            )
        )
        timeline_count += 1

    for lang in ("vi_VN", "en_US"):
        payload = _build_static_catalog_payload(lang)
        db.session.merge(
            StaticAsset(
                patch_version="16.23.1",
                lang=lang,
                champions_jsonb=payload["champions"],
                items_jsonb=payload["items"],
                runes_jsonb=payload["runes"],
                spells_jsonb=payload["spells"],
                synced_at=now,
            )
        )

    db.session.commit()
    return {
        "players": 1,
        "matches": match_count,
        "participants": participant_count,
        "timelines": timeline_count,
        "staticAssets": 2,
    }


def register_cli(app: Flask) -> None:
    """Register custom Flask CLI commands on the application."""

    @app.cli.command("seed-demo")
    def seed_demo_command() -> None:
        """Seed idempotent demo data (player, 10 matches, timelines, static catalogs)."""
        counts = seed_demo_data()
        click.echo(
            f"Seeded demo data for {DEMO_PUUID}: "
            f"{counts['players']} player, {counts['matches']} matches, "
            f"{counts['participants']} participants, {counts['timelines']} timelines, "
            f"{counts['staticAssets']} static catalogs."
        )

    @app.cli.command("clear-demo")
    def clear_demo_command() -> None:
        """Delete seeded demo player (Player1#VN2 / demo-puuid) and its demo matches from DB & Redis."""
        from .extensions import get_redis

        demo_match_ids = [f"VN2_49281726{i}" for i in range(10)]
        deleted_participants = (
            db.session.query(MatchParticipant)
            .filter((MatchParticipant.puuid == DEMO_PUUID) | (MatchParticipant.match_id.in_(demo_match_ids)))
            .delete(synchronize_session=False)
        )
        deleted_timelines = (
            db.session.query(MatchTimeline)
            .filter(MatchTimeline.match_id.in_(demo_match_ids))
            .delete(synchronize_session=False)
        )
        deleted_matches = (
            db.session.query(Match)
            .filter(Match.match_id.in_(demo_match_ids))
            .delete(synchronize_session=False)
        )
        deleted_players = (
            db.session.query(Player)
            .filter((Player.puuid == DEMO_PUUID) | ((Player.game_name == "Player1") & (Player.tag_line == "VN2")))
            .delete(synchronize_session=False)
        )
        for asset in db.session.query(StaticAsset).filter_by(patch_version="16.23.1").all():
            if len(asset.champions_jsonb or {}) <= 15:
                db.session.delete(asset)
        db.session.commit()
        try:
            r = get_redis()
            r.delete(
                "player:riotid:vn2:player1:vn2",
                f"sync:cooldown:{DEMO_PUUID}",
                "ddragon:catalog:16.23.1:vi_VN",
                "ddragon:catalog:16.23.1:en_US",
            )
        except Exception:
            pass
        click.echo(
            f"Cleared demo data: {deleted_players} players, {deleted_matches} matches, "
            f"{deleted_participants} participants, {deleted_timelines} timelines."
        )

    @app.cli.command("crawl-matches")
    @click.option("--region", default="vn2", show_default=True, help="Riot platform region.")
    @click.option("--target", default=200, type=click.IntRange(min=1), show_default=True, help="Target number of new matches.")
    @click.option("--queue-id", default=420, type=click.IntRange(min=0), show_default=True, help="Queue ID filter (420=Ranked Solo).")
    @click.option("--seed", default=None, help="Optional seed Riot ID in GameName#TagLine format.")
    @click.option(
        "--tier",
        default="challenger",
        type=click.Choice(["challenger", "grandmaster", "master"], case_sensitive=False),
        show_default=True,
        help="Apex tier when --seed is omitted.",
    )
    @click.option("--matches-per-player", default=20, type=click.IntRange(min=1, max=100), show_default=True, help="Match IDs fetched per player.")
    def crawl_matches_command(
        region: str,
        target: int,
        queue_id: int,
        seed: str | None,
        tier: str,
        matches_per_player: int,
    ) -> None:
        """Crawl ranked matches with timelines via BFS snowball."""
        from .services.crawler_service import crawl_matches

        summary = crawl_matches(
            region=region,
            target_matches=target,
            queue_id=queue_id,
            seed_riot_id=seed,
            tier=tier,
            matches_per_player=matches_per_player,
            progress_callback=lambda done, total, mid: click.echo(f"[{done}/{total}] Crawled {mid}"),
        )
        click.echo(
            f"Crawled {summary['crawledNew']} new matches in {summary['region']} "
            f"(visited {summary['visitedPlayers']} players, skipped_existing={summary['skippedExisting']}, "
            f"remake={summary['skippedRemake']}, no_timeline={summary['skippedNoTimeline']})."
        )

    @app.cli.command("train-win-model")
    @click.option("--output", default=None, help="Optional output path for win_prob_model.pkl.")
    @click.option("--min-matches", default=6, type=click.IntRange(min=1), show_default=True, help="Minimum matches required.")
    def train_win_model_command(output: str | None, min_matches: int) -> None:
        """Train LightGBM win probability model with Leave-One-Match-Out statistics."""
        from .ml.model import train_win_probability_model

        res = train_win_probability_model(output_path=output, min_matches=min_matches)
        click.echo(
            f"Trained LightGBM win model -> {res['modelPath']} "
            f"(AUC={res['auc']}, LogLoss={res['logLoss']}, "
            f"trainMatches={res['trainMatches']}, valMatches={res['valMatches']})."
        )

    @app.cli.command("prune-logs")
    @click.option(
        "--days",
        default=None,
        type=click.IntRange(min=1, max=3650),
        help="Delete app_logs older than N days (defaults to LOG_RETENTION_DAYS).",
    )
    def prune_logs_command(days: int | None) -> None:
        """Delete old rows from app_logs according to retention policy."""
        from datetime import datetime, timedelta, timezone
        from flask import current_app
        from sqlalchemy import delete
        from .models import AppLog

        retention = days if days is not None else int(current_app.config.get("LOG_RETENTION_DAYS", 30))
        cutoff = datetime.now(timezone.utc) - timedelta(days=retention)
        result = db.session.execute(delete(AppLog).where(AppLog.created_at < cutoff))
        db.session.commit()
        deleted = int(result.rowcount or 0)
        click.echo(f"Pruned {deleted} app_logs rows older than {retention} day(s).")
