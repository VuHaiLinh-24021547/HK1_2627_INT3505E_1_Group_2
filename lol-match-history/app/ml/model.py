"""LightGBM Win Probability training, persistence, and Match Review WPA% inference."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from flask import current_app
from lightgbm import Booster, LGBMClassifier
from sklearn.metrics import log_loss, roc_auc_score
from sqlalchemy import select

log = logging.getLogger("app.ml.model")

from ..extensions import db
from ..models import Match, MatchParticipant, MatchTimeline
from .features import (
    FEATURE_NAMES,
    _estimate_event_gold_swing,
    _participant_team_map,
    extract_match_frames_dataset,
    interpolate_state_at_timestamp,
    resolve_participant_id_map,
    state_to_feature_vector,
)
from .stats_store import MatchupStatsStore

_HIGHLIGHT_EVENT_TYPES = frozenset({"CHAMPION_KILL", "ELITE_MONSTER_KILL", "BUILDING_KILL"})
_NON_DIRECTIONAL_FEATURES = frozenset({"minute", "total_kills"})
_MONOTONE_CONSTRAINTS = [0 if name in _NON_DIRECTIONAL_FEATURES else 1 for name in FEATURE_NAMES]
BUNDLED_MODEL_PATH = Path(__file__).resolve().parent / "artifacts" / "win_prob_model.pkl"


def _primary_model_path() -> Path:
    configured = current_app.config.get("ML_MODEL_PATH")
    if configured:
        return Path(configured)
    return Path(current_app.instance_path) / "ml" / "win_prob_model.pkl"


def _default_model_path() -> Path:
    primary = _primary_model_path()
    if primary.is_file():
        return primary
    if not current_app.config.get("TESTING") and BUNDLED_MODEL_PATH.is_file():
        return BUNDLED_MODEL_PATH
    return primary


def heuristic_blue_win_prob(state: dict[str, Any]) -> float:
    """Logistic fallback estimating blue-side win probability (0..1) when no trained model exists."""
    init_logit = (float(state.get("initial_win_rate", 0.5)) - 0.5) * 4.0
    gold_score = float(state.get("blue_gold_diff", 0.0)) / 3000.0
    xp_score = float(state.get("blue_xp_diff", 0.0)) / 3500.0
    obj_score = (
        0.20 * float(state.get("blue_kills_diff", 0.0))
        + 0.45 * float(state.get("blue_dragons_diff", 0.0))
        + 0.30 * float(state.get("blue_heralds_diff", 0.0))
        + 0.12 * float(state.get("blue_grubs_diff", 0.0))
        + 1.10 * float(state.get("blue_barons_diff", 0.0))
        + 0.35 * float(state.get("blue_towers_diff", 0.0))
        + 0.80 * float(state.get("blue_inhibitors_diff", 0.0))
    )
    scale_score = (float(state.get("blue_time_wr_diff", 0.0)) + 0.5 * float(state.get("blue_scaling_diff", 0.0))) * 2.5
    z = max(-10.0, min(10.0, init_logit + gold_score + xp_score + obj_score + scale_score))
    return float(1.0 / (1.0 + math.exp(-z)))


def _sig_path(model_path: Path) -> Path:
    return model_path.with_name(model_path.name + ".sig")


def _compute_hmac_hex(raw: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def load_win_model(model_path: str | Path | None = None) -> dict[str, Any] | None:
    """Load persisted safe JSON LightGBM bundle with HMAC verification & in-memory caching."""
    path = Path(model_path) if model_path is not None else _default_model_path()
    if not path.is_file():
        return None

    mtime_ns = path.stat().st_mtime_ns
    cache_key = (str(path.resolve()), mtime_ns)
    cache = current_app.extensions.setdefault("ml_model_cache", {})
    if cache_key in cache:
        return cache[cache_key]

    raw = path.read_bytes()
    sig_file = _sig_path(path)
    secret = str(current_app.config.get("SECRET_KEY") or "")
    if sig_file.is_file() and secret:
        expected_sig = sig_file.read_text(encoding="utf-8").strip()
        actual_sig = _compute_hmac_hex(raw, secret)
        if not hmac.compare_digest(expected_sig, actual_sig):
            log.warning("Rejected ML model at %s: HMAC signature mismatch (possible tampering).", path)
            return None

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        log.warning("Refusing to load legacy/non-JSON model file at %s; re-run 'flask train-win-model'.", path)
        return None

    if not isinstance(payload, dict) or payload.get("format") != "lgbm_json_v1":
        return None
    booster_str = payload.get("booster_str")
    stats_store = payload.get("stats_store")
    if not isinstance(booster_str, str) or not isinstance(stats_store, dict):
        return None

    bundle = {
        "model": Booster(model_str=booster_str),
        "stats_store": stats_store,
        "feature_names": payload.get("feature_names") or list(FEATURE_NAMES),
        "metrics": payload.get("metrics"),
    }
    cache[cache_key] = bundle
    return bundle


def _split_matches_by_id(records: list[tuple[Match, list[MatchParticipant], MatchTimeline]]) -> tuple[list, list]:
    """Deterministic 80/20 split by `match_id`, keeping both outcome classes in train when available."""
    ordered = sorted(records, key=lambda r: r[0].match_id)
    n = len(ordered)
    val_size = max(1, round(n * 0.2))
    train = ordered[:-val_size]
    val = ordered[-val_size:]

    train_labels = {m.winning_team_id for m, _, _ in train}
    all_labels = {m.winning_team_id for m, _, _ in ordered}
    if len(all_labels) == 2 and len(train_labels) < 2 and len(val) > 1:
        # Swap one element so train contains both outcomes
        for idx, item in enumerate(val):
            if item[0].winning_team_id not in train_labels:
                train.append(item)
                val.pop(idx)
                break
    return train, val


def train_win_probability_model(
    output_path: str | Path | None = None,
    min_matches: int = 6,
    random_state: int = 42,
) -> dict[str, Any]:
    """Train LightGBM win probability classifier with Leave-One-Match-Out stats & save `.pkl`."""
    rows = db.session.execute(
        select(Match, MatchTimeline)
        .join(MatchTimeline, Match.match_id == MatchTimeline.match_id)
        .where(Match.game_duration >= 600)
        .order_by(Match.match_id.asc())
    ).all()

    match_ids = [m.match_id for m, _ in rows]
    participants_by_match: dict[str, list[MatchParticipant]] = defaultdict(list)
    if match_ids:
        all_parts = (
            db.session.execute(
                select(MatchParticipant)
                .where(MatchParticipant.match_id.in_(match_ids))
                .order_by(MatchParticipant.team_id.asc(), MatchParticipant.puuid.asc())
            )
            .scalars()
            .all()
        )
        for p in all_parts:
            participants_by_match[p.match_id].append(p)

    valid_records = [
        (m, participants_by_match[m.match_id], tl)
        for m, tl in rows
        if len(participants_by_match[m.match_id]) >= 10 and len(tl.frames_jsonb or []) >= 2
    ]

    if len(valid_records) < min_matches:
        raise ValueError(
            f"Need at least {min_matches} valid matches with >=10 participants and timelines (found {len(valid_records)})."
        )

    train_records, val_records = _split_matches_by_id(valid_records)

    # Fit MatchupStatsStore strictly on training matches to prevent val leakage
    stats_store = MatchupStatsStore(prior_weight=6.0)
    for m, parts, _ in train_records:
        stats_store.add_match(parts, m.game_duration)

    X_train_list: list[np.ndarray] = []
    y_train_list: list[int] = []
    for m, parts, tl in train_records:
        for item in extract_match_frames_dataset(m, parts, tl, stats_store, leave_one_out=True):
            X_train_list.append(item["features"])
            y_train_list.append(item["label"])

    X_val_list: list[np.ndarray] = []
    y_val_list: list[int] = []
    for m, parts, tl in val_records:
        for item in extract_match_frames_dataset(m, parts, tl, stats_store, leave_one_out=False):
            X_val_list.append(item["features"])
            y_val_list.append(item["label"])

    X_train = np.vstack(X_train_list)
    y_train = np.asarray(y_train_list, dtype=np.int32)
    X_val = np.vstack(X_val_list)
    y_val = np.asarray(y_val_list, dtype=np.int32)

    # Scale min_child_samples across multiple matches (~28 frames/match) to avoid match-ID memorization
    min_child = max(2, min(60, len(X_train) // 80))
    clf = LGBMClassifier(
        max_depth=4,
        reg_lambda=10.0,
        num_leaves=15,
        learning_rate=0.04,
        n_estimators=120,
        min_child_samples=min_child,
        colsample_bytree=0.75,
        monotone_constraints=_MONOTONE_CONSTRAINTS,
        random_state=random_state,
        verbose=-1,
    )
    clf.fit(X_train, y_train)

    val_probs = clf.predict_proba(X_val)[:, 1]
    val_loss = float(log_loss(y_val, val_probs, labels=[0, 1]))
    auc_val: float | None = None
    if len(set(y_val.tolist())) == 2:
        auc_val = float(round(roc_auc_score(y_val, val_probs), 4))

    metrics: dict[str, Any] = {
        "auc": auc_val,
        "logLoss": round(val_loss, 4),
        "trainMatches": len(train_records),
        "valMatches": len(val_records),
        "trainSamples": int(len(X_train)),
        "valSamples": int(len(X_val)),
    }

    target_path = Path(output_path) if output_path is not None else _primary_model_path()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    bundle_json = {
        "format": "lgbm_json_v1",
        "booster_str": clf.booster_.model_to_string(),
        "stats_store": stats_store.to_dict(),
        "feature_names": list(FEATURE_NAMES),
        "metrics": metrics,
    }
    raw_bytes = json.dumps(bundle_json, ensure_ascii=False).encode("utf-8")
    target_path.write_bytes(raw_bytes)
    secret = str(current_app.config.get("SECRET_KEY") or "")
    if secret:
        _sig_path(target_path).write_text(_compute_hmac_hex(raw_bytes, secret), encoding="utf-8")

    # Invalidate any cached entry for this path
    current_app.extensions.pop("ml_model_cache", None)

    return {**metrics, "modelPath": str(target_path)}


def _predict_blue_probs(states: list[dict[str, Any]], model: Any | None) -> list[float]:
    if not states:
        return []
    if model is None:
        return [heuristic_blue_win_prob(s) for s in states]
    mat = np.vstack([state_to_feature_vector(s) for s in states])
    if hasattr(model, "predict_proba"):
        probs = model.predict_proba(mat)[:, 1]
    else:
        probs = model.predict(mat)
    return [float(max(0.001, min(0.999, p))) for p in probs]


def _event_label(ev: dict[str, Any]) -> str:
    ev_type = ev.get("type")
    if ev_type == "CHAMPION_KILL":
        return "Kill Trade"
    if ev_type == "ELITE_MONSTER_KILL":
        monster = str(ev.get("monsterType") or "OBJECTIVE").upper()
        mapping = {
            "BARON_NASHOR": "Baron Nashor",
            "DRAGON": "Dragon",
            "RIFTHERALD": "Rift Herald",
            "HORDE": "Void Grubs",
        }
        return mapping.get(monster, monster.title())
    if ev_type == "BUILDING_KILL":
        return "Inhibitor" if str(ev.get("buildingType") or "").upper() == "INHIBITOR_BUILDING" else "Tower"
    return str(ev_type or "Event")


def analyze_match_review(
    match: Match,
    participants: list[MatchParticipant],
    timeline: MatchTimeline | None,
    focus_puuid: str | None = None,
    model_path: str | Path | None = None,
) -> dict[str, Any]:
    """Generate `analytics` section for `GET /matches/{matchId}/review` matching OpenAPI schema."""
    bundle = load_win_model(model_path=model_path)
    model = bundle["model"] if bundle else None
    model_source = "lightgbm" if bundle else "heuristic"
    model_metrics = bundle.get("metrics") if bundle else None
    stats_store = (
        MatchupStatsStore.from_dict(bundle["stats_store"])
        if bundle and isinstance(bundle.get("stats_store"), dict)
        else MatchupStatsStore()
    )

    initial_wr, lane_matchups = stats_store.compute_initial_win_rate(participants)
    focus_player = next((p for p in participants if focus_puuid and p.puuid == focus_puuid), None)
    focus_team = focus_player.team_id if focus_player is not None else 100

    def _to_focus_prob(blue_prob_0_1: float) -> float:
        p = blue_prob_0_1 if focus_team == 100 else (1.0 - blue_prob_0_1)
        return round(p * 100.0, 1)

    if timeline is None or not (timeline.frames_jsonb or []):
        init_blue_pct = round(initial_wr * 100.0, 1)
        init_focus_pct = _to_focus_prob(initial_wr)
        return {
            "modelSource": model_source,
            "modelMetrics": model_metrics,
            "initialBlueWinRate": init_blue_pct,
            "laneMatchups": lane_matchups,
            "winProbabilityFrames": [
                {
                    "minute": 0,
                    "blueWinProb": init_blue_pct,
                    "focusWinProb": init_focus_pct,
                    "focusImpactDelta": 0.0,
                    "focusImpactCumulative": 0.0,
                }
            ],
            "eventTimeline": [],
            "highlights": [],
            "playerContributions": [
                {
                    "puuid": p.puuid,
                    "riotId": f"{p.riot_id_name}#{p.riot_id_tagline}" if p.riot_id_name and p.riot_id_tagline else p.riot_id_name,
                    "teamId": p.team_id,
                    "teamPosition": p.team_position,
                    "championId": p.champion_id,
                    "isFocus": bool(focus_puuid and p.puuid == focus_puuid),
                    "totalImpact": 0.0,
                    "combatImpact": 0.0,
                    "objectiveImpact": 0.0,
                    "laningImpact": 0.0,
                }
                for p in participants
            ],
        }

    frame_rows = extract_match_frames_dataset(match, participants, timeline, stats_store, leave_one_out=False)
    frame_probs = _predict_blue_probs([r["state"] for r in frame_rows], model)

    eff_focus_puuid = focus_player.puuid if focus_player is not None else None

    win_prob_frames: list[dict[str, Any]] = []
    for row, blue_p in zip(frame_rows, frame_probs):
        blue_pct = round(blue_p * 100.0, 1)
        focus_pct = _to_focus_prob(blue_p)
        win_prob_frames.append(
            {
                "minute": row["minute"],
                "blueWinProb": blue_pct,
                "focusWinProb": focus_pct,
                "focusImpactDelta": 0.0,
                "focusImpactCumulative": 0.0,
            }
        )

    # Accurate participant lookup by 1..10 id (via timeline puuid or canonical role order)
    pid_to_participant: dict[int, MatchParticipant] = resolve_participant_id_map(participants, timeline=timeline)
    pid_team = _participant_team_map(participants, timeline=timeline)

    # Impact buckets per puuid
    combat_by_puuid: dict[str, float] = defaultdict(float)
    obj_by_puuid: dict[str, float] = defaultdict(float)
    laning_by_puuid: dict[str, float] = defaultdict(float)

    events_sorted = sorted(list(timeline.events_jsonb or []), key=lambda e: int(e.get("timestampMs") or 0))
    relevant_indices = [idx for idx, ev in enumerate(events_sorted) if ev.get("type") in _HIGHLIGHT_EVENT_TYPES]

    before_states: list[dict[str, Any]] = []
    after_states: list[dict[str, Any]] = []
    for idx in relevant_indices:
        ev = events_sorted[idx]
        ts_ms = int(ev.get("timestampMs") or 0)
        swing = _estimate_event_gold_swing(ev, pid_team)
        before_states.append(
            interpolate_state_at_timestamp(
                frame_rows,
                events_sorted,
                participants,
                stats_store,
                initial_wr,
                ts_ms,
                idx - 1,
                gold_offset=-0.5 * swing,
                timeline=timeline,
            )
        )
        after_states.append(
            interpolate_state_at_timestamp(
                frame_rows,
                events_sorted,
                participants,
                stats_store,
                initial_wr,
                ts_ms,
                idx,
                gold_offset=0.5 * swing,
                timeline=timeline,
            )
        )

    before_probs = _predict_blue_probs(before_states, model)
    event_probs = _predict_blue_probs(after_states, model)

    event_timeline: list[dict[str, Any]] = []
    focus_event_deltas: list[tuple[int, float]] = []

    for seq, (ev_idx, blue_before, blue_p) in enumerate(zip(relevant_indices, before_probs, event_probs), start=1):
        ev = events_sorted[ev_idx]
        ts_ms = int(ev.get("timestampMs") or 0)
        minute = int(ts_ms // 60000)
        blue_pct = round(blue_p * 100.0, 1)
        focus_before = _to_focus_prob(blue_before)
        focus_pct = _to_focus_prob(blue_p)
        prob_delta = round(focus_pct - focus_before, 1)

        killer_id = ev.get("killerId")
        victim_id = ev.get("victimId")
        assist_ids = [int(a) for a in (ev.get("assistingParticipantIds") or [])]

        killer_p = pid_to_participant.get(int(killer_id)) if killer_id is not None else None
        victim_p = pid_to_participant.get(int(victim_id)) if victim_id is not None else None
        assist_champs = [
            pid_to_participant[aid].champion_id
            for aid in assist_ids
            if aid in pid_to_participant
        ]

        killer_team: int | None = ev.get("killerTeamId")
        if killer_team is None and killer_p is not None:
            killer_team = killer_p.team_id
        elif killer_team is None and ev.get("type") == "BUILDING_KILL" and ev.get("teamId") in {100, 200}:
            killer_team = 200 if ev["teamId"] == 100 else 100

        # Allocate WPA% swing relative to the acting team
        team_signed_delta = (
            prob_delta if (killer_team == focus_team) else (-prob_delta if killer_team in {100, 200} else 0.0)
        )
        focus_personal_delta = 0.0
        if ev.get("type") == "CHAMPION_KILL":
            if killer_p is not None:
                share = 0.7 if assist_ids else 1.0
                delta_val = team_signed_delta * share
                combat_by_puuid[killer_p.puuid] += delta_val
                if killer_p.puuid == eff_focus_puuid:
                    focus_personal_delta += delta_val
            if assist_ids:
                per_assist = (team_signed_delta * 0.3) / len(assist_ids)
                for aid in assist_ids:
                    ap = pid_to_participant.get(aid)
                    if ap is not None:
                        combat_by_puuid[ap.puuid] += per_assist
                        if ap.puuid == eff_focus_puuid:
                            focus_personal_delta += per_assist
            if victim_p is not None:
                victim_loss = abs(team_signed_delta) * 0.5
                combat_by_puuid[victim_p.puuid] -= victim_loss
                if victim_p.puuid == eff_focus_puuid:
                    focus_personal_delta -= victim_loss
        elif ev.get("type") in {"ELITE_MONSTER_KILL", "BUILDING_KILL"}:
            team_members = [p for p in participants if p.team_id == killer_team]
            if killer_p is not None and killer_p in team_members:
                killer_share = team_signed_delta * 0.5
                obj_by_puuid[killer_p.puuid] += killer_share
                if killer_p.puuid == eff_focus_puuid:
                    focus_personal_delta += killer_share
                others = [p for p in team_members if p.puuid != killer_p.puuid]
                if others:
                    per_other = (team_signed_delta * 0.5) / len(others)
                    for op in others:
                        obj_by_puuid[op.puuid] += per_other
                        if op.puuid == eff_focus_puuid:
                            focus_personal_delta += per_other
            elif team_members:
                per_member = team_signed_delta / len(team_members)
                for tm in team_members:
                    obj_by_puuid[tm.puuid] += per_member
                    if tm.puuid == eff_focus_puuid:
                        focus_personal_delta += per_member

        focus_event_deltas.append((ts_ms, focus_personal_delta))
        pt_id = f"pt-{seq}-{ts_ms}"
        pos = ev.get("position")
        ev_entry: dict[str, Any] = {
            "id": pt_id,
            "timestampMs": ts_ms,
            "minute": minute,
            "kind": ev.get("type"),
            "blueWinProb": blue_pct,
            "focusWinProb": focus_pct,
            "probDelta": prob_delta,
            "focusImpactDelta": round(focus_personal_delta, 1),
            "focusImpactCumulative": 0.0,
            "killerTeamId": killer_team,
            "killerChampionId": killer_p.champion_id if killer_p else None,
            "victimChampionId": victim_p.champion_id if victim_p else None,
            "assistChampionIds": assist_champs,
            "position": pos if isinstance(pos, dict) else None,
        }
        event_timeline.append(ev_entry)

    # Estimate laningImpact from @15m (or nearest frame) gold/cs advantage vs lane opponent
    early_row = min(frame_rows, key=lambda r: abs(r["minute"] - 15))
    early_pframes = (
        next(
            (
                f.get("participants") or {}
                for f in (timeline.frames_jsonb or [])
                if int(f.get("minute") or 0) == early_row["minute"]
            ),
            {},
        )
    )
    gold_by_pid = {int(k): int(v.get("gold") or 0) for k, v in early_pframes.items()}
    for pid, p in pid_to_participant.items():
        opp_pid = pid + 5 if pid <= 5 else pid - 5
        if pid in gold_by_pid and opp_pid in gold_by_pid:
            laning_by_puuid[p.puuid] = round((gold_by_pid[pid] - gold_by_pid[opp_pid]) / 300.0, 2)
        else:
            # Fallback using direct gold advantage over lane counterpart
            opp_p = pid_to_participant.get(opp_pid)
            opp_gold = opp_p.gold_earned if opp_p is not None else 11000
            laning_by_puuid[p.puuid] = round((p.gold_earned - opp_gold) / 1000.0, 2)

    # Build focus player's per-minute laning progression (0..15m, then held at @15m laningImpact)
    focus_pid = next((pid for pid, p in pid_to_participant.items() if p.puuid == eff_focus_puuid), None)
    focus_opp_pid = (focus_pid + 5 if focus_pid <= 5 else focus_pid - 5) if focus_pid is not None else None
    focus_final_laning = laning_by_puuid.get(eff_focus_puuid, 0.0) if eff_focus_puuid else 0.0
    laning_cap_ms = max(early_row["minute"], 1) * 60_000
    frame_laning_by_min: dict[int, float] = {}
    for f in timeline.frames_jsonb or []:
        m = int(f.get("minute") or 0)
        if m == 0 or focus_pid is None or focus_opp_pid is None:
            frame_laning_by_min[m] = 0.0
        elif m <= early_row["minute"]:
            pf = f.get("participants") or {}
            fg = int((pf.get(str(focus_pid)) or {}).get("gold") or 0)
            og = int((pf.get(str(focus_opp_pid)) or {}).get("gold") or 0)
            frame_laning_by_min[m] = (fg - og) / 300.0
        else:
            frame_laning_by_min[m] = focus_final_laning

    def _laning_at_ts(ts_ms: int) -> float:
        if ts_ms <= 0 or eff_focus_puuid is None:
            return 0.0
        if ts_ms >= laning_cap_ms:
            return focus_final_laning
        sorted_mins = sorted(frame_laning_by_min)
        if not sorted_mins:
            return 0.0
        m_float = ts_ms / 60_000
        m_low = max((m for m in sorted_mins if m <= m_float), default=sorted_mins[0])
        m_high = min((m for m in sorted_mins if m >= m_float), default=sorted_mins[-1])
        v_low = frame_laning_by_min[m_low]
        v_high = frame_laning_by_min[m_high]
        if m_high == m_low:
            return v_low
        return v_low + (v_high - v_low) * ((m_float - m_low) / (m_high - m_low))

    # Populate cumulative personal contribution across eventTimeline & winProbabilityFrames
    running_ev_impact = 0.0
    for ev_entry, (ts_ms, p_delta) in zip(event_timeline, focus_event_deltas):
        running_ev_impact += p_delta
        ev_entry["focusImpactCumulative"] = round(running_ev_impact + _laning_at_ts(ts_ms), 1)

    prev_frame_cum = 0.0
    ev_ptr = 0
    running_frame_ev_impact = 0.0
    for wf in win_prob_frames:
        f_ts = int(wf["minute"]) * 60_000
        while ev_ptr < len(focus_event_deltas) and focus_event_deltas[ev_ptr][0] <= f_ts:
            running_frame_ev_impact += focus_event_deltas[ev_ptr][1]
            ev_ptr += 1
        curr_cum = round(running_frame_ev_impact + _laning_at_ts(f_ts), 1)
        wf["focusImpactCumulative"] = curr_cum
        wf["focusImpactDelta"] = round(curr_cum - prev_frame_cum, 1) if wf["minute"] > 0 else 0.0
        prev_frame_cum = curr_cum

    highlights_raw = sorted(
        zip(event_timeline, [events_sorted[i] for i in relevant_indices]),
        key=lambda pair: abs(pair[0]["probDelta"]),
        reverse=True,
    )[:5]
    highlights = [
        {
            "pointId": ev_out["id"],
            "timestampMs": ev_out["timestampMs"],
            "kind": ev_out["kind"],
            "label": _event_label(raw_ev),
            "probDelta": ev_out["probDelta"],
            "focusWinProb": ev_out["focusWinProb"],
        }
        for ev_out, raw_ev in highlights_raw
    ]

    player_contributions: list[dict[str, Any]] = []
    for p in participants:
        c_imp = round(combat_by_puuid.get(p.puuid, 0.0), 2)
        o_imp = round(obj_by_puuid.get(p.puuid, 0.0), 2)
        l_imp = round(laning_by_puuid.get(p.puuid, 0.0), 2)
        total = round(c_imp + o_imp + l_imp, 2)
        riot_id = f"{p.riot_id_name}#{p.riot_id_tagline}" if p.riot_id_name and p.riot_id_tagline else p.riot_id_name
        player_contributions.append(
            {
                "puuid": p.puuid,
                "riotId": riot_id,
                "teamId": p.team_id,
                "teamPosition": p.team_position,
                "championId": p.champion_id,
                "isFocus": bool(focus_puuid and p.puuid == focus_puuid),
                "totalImpact": total,
                "combatImpact": c_imp,
                "objectiveImpact": o_imp,
                "laningImpact": l_imp,
            }
        )

    return {
        "modelSource": model_source,
        "modelMetrics": model_metrics,
        "initialBlueWinRate": round(initial_wr * 100.0, 1),
        "laneMatchups": lane_matchups,
        "winProbabilityFrames": win_prob_frames,
        "eventTimeline": event_timeline,
        "highlights": highlights,
        "playerContributions": player_contributions,
    }
