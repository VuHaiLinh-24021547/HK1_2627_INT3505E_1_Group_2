"""Feature extraction and timestamp interpolation for LightGBM win probability modeling."""
from __future__ import annotations

from typing import Any

import numpy as np

from .stats_store import STANDARD_POSITIONS, MatchupStatsStore, duration_to_phase

_ROLE_INDEX = {pos: idx for idx, pos in enumerate(STANDARD_POSITIONS)}

FEATURE_NAMES: list[str] = [
    "minute",
    "initial_win_rate",
    "blue_time_wr_diff",
    "blue_scaling_diff",
    "blue_gold_diff",
    "blue_xp_diff",
    "blue_cs_diff",
    "blue_level_diff",
    "blue_gold_diff_per_min",
    "blue_xp_diff_per_min",
    "blue_kills_diff",
    "blue_barons_diff",
    "blue_dragons_diff",
    "blue_heralds_diff",
    "blue_grubs_diff",
    "blue_towers_diff",
    "blue_inhibitors_diff",
    "total_kills",
]


def resolve_participant_id_map(participants: list[Any], timeline: Any | None = None) -> dict[int, Any]:
    """Map Riot 1-based `participantId` (`1..5` blue, `6..10` red) accurately to `participants`."""
    frames: list[dict[str, Any]] = []
    if timeline is not None:
        raw_frames = timeline.frames_jsonb if hasattr(timeline, "frames_jsonb") else (
            timeline.get("frames") if isinstance(timeline, dict) else None
        )
        frames = list(raw_frames or [])

    pid_puuid: dict[int, str] = {}
    for frame in frames:
        p_dict = frame.get("participants") if isinstance(frame, dict) else None
        if not isinstance(p_dict, dict):
            continue
        for pid_str, pf in p_dict.items():
            if isinstance(pf, dict) and pf.get("puuid"):
                pid_puuid[int(pid_str)] = str(pf["puuid"])
        if pid_puuid:
            break

    def _get_puuid(p: Any) -> str:
        return str((p.puuid if hasattr(p, "puuid") else p.get("puuid")) or "")

    def _get_team(p: Any) -> int:
        return int(p.team_id if hasattr(p, "team_id") else p["teamId"])

    def _get_pos(p: Any) -> str:
        return str((p.team_position if hasattr(p, "team_position") else p.get("teamPosition")) or "").upper()

    by_puuid = {_get_puuid(p): p for p in participants if _get_puuid(p)}
    pid_to_p: dict[int, Any] = {}
    assigned_obj_ids: set[int] = set()

    for pid, puuid in pid_puuid.items():
        if 1 <= pid <= 10 and puuid in by_puuid:
            p_obj = by_puuid[puuid]
            pid_to_p[pid] = p_obj
            assigned_obj_ids.add(id(p_obj))

    for team_id, base_pid in ((100, 1), (200, 6)):
        team_members = [p for p in participants if _get_team(p) == team_id and id(p) not in assigned_obj_ids]
        team_members.sort(key=lambda p: (_ROLE_INDEX.get(_get_pos(p), 99), _get_puuid(p)))

        # First place standard roles directly into canonical lobby slots (TOP=1/6 .. UTILITY=5/10)
        leftovers: list[Any] = []
        for p in team_members:
            role_offset = _ROLE_INDEX.get(_get_pos(p))
            target_slot = (base_pid + role_offset) if role_offset is not None else None
            if target_slot is not None and target_slot not in pid_to_p:
                pid_to_p[target_slot] = p
                assigned_obj_ids.add(id(p))
            else:
                leftovers.append(p)

        open_slots = [s for s in range(base_pid, base_pid + 5) if s not in pid_to_p]
        for slot, p in zip(open_slots, leftovers):
            pid_to_p[slot] = p
            assigned_obj_ids.add(id(p))

    return pid_to_p


def _participant_team_map(participants: list[Any], timeline: Any | None = None) -> dict[int, int]:
    """Map 1-based timeline participantId (1..5 -> 100, 6..10 -> 200) to teamId."""
    pid_to_p = resolve_participant_id_map(participants, timeline=timeline)
    mapping: dict[int, int] = {}
    for pid, p in pid_to_p.items():
        mapping[pid] = int(p.team_id if hasattr(p, "team_id") else p["teamId"])
    for pid in range(1, 11):
        mapping.setdefault(pid, 100 if pid <= 5 else 200)
    return mapping


def _empty_counters() -> dict[str, int]:
    return {
        "blue_kills": 0,
        "red_kills": 0,
        "blue_barons": 0,
        "red_barons": 0,
        "blue_dragons": 0,
        "red_dragons": 0,
        "blue_heralds": 0,
        "red_heralds": 0,
        "blue_grubs": 0,
        "red_grubs": 0,
        "blue_towers": 0,
        "red_towers": 0,
        "blue_inhibitors": 0,
        "red_inhibitors": 0,
    }


def _apply_event(counters: dict[str, int], ev: dict[str, Any], pid_team: dict[int, int]) -> None:
    ev_type = ev.get("type")
    if ev_type == "CHAMPION_KILL":
        killer_id = int(ev.get("killerId") or 0)
        team = pid_team.get(killer_id)
        if team == 100:
            counters["blue_kills"] += 1
        elif team == 200:
            counters["red_kills"] += 1
    elif ev_type == "ELITE_MONSTER_KILL":
        team = ev.get("killerTeamId")
        if team is None and ev.get("killerId") is not None:
            team = pid_team.get(int(ev["killerId"]))
        monster = str(ev.get("monsterType") or "").upper()
        prefix = "blue" if team == 100 else ("red" if team == 200 else None)
        if not prefix:
            return
        if monster == "BARON_NASHOR":
            counters[f"{prefix}_barons"] += 1
        elif monster == "DRAGON":
            counters[f"{prefix}_dragons"] += 1
        elif monster == "RIFTHERALD":
            counters[f"{prefix}_heralds"] += 1
        elif monster == "HORDE":
            counters[f"{prefix}_grubs"] += 1
    elif ev_type == "BUILDING_KILL":
        lost_team = ev.get("teamId")
        killer_prefix = "blue" if lost_team == 200 else ("red" if lost_team == 100 else None)
        if not killer_prefix:
            return
        btype = str(ev.get("buildingType") or "").upper()
        if btype == "TOWER_BUILDING":
            counters[f"{killer_prefix}_towers"] += 1
        elif btype == "INHIBITOR_BUILDING":
            counters[f"{killer_prefix}_inhibitors"] += 1


def state_to_feature_vector(state: dict[str, Any]) -> np.ndarray:
    """Convert a state dict into a 1D float64 numpy array ordered by `FEATURE_NAMES`."""
    return np.asarray([float(state.get(name, 0.0)) for name in FEATURE_NAMES], dtype=np.float64)


def build_state_dict(
    minute: float,
    initial_win_rate: float,
    blue_time_wr_diff: float,
    blue_scaling_diff: float,
    blue_gold_diff: float,
    blue_xp_diff: float,
    blue_cs_diff: float,
    blue_level_diff: float,
    counters: dict[str, int],
) -> dict[str, Any]:
    eff_min = max(1.0, float(minute))
    return {
        "minute": float(minute),
        "initial_win_rate": float(initial_win_rate),
        "blue_time_wr_diff": float(blue_time_wr_diff),
        "blue_scaling_diff": float(blue_scaling_diff),
        "blue_gold_diff": float(blue_gold_diff),
        "blue_xp_diff": float(blue_xp_diff),
        "blue_cs_diff": float(blue_cs_diff),
        "blue_level_diff": float(blue_level_diff),
        "blue_gold_diff_per_min": float(blue_gold_diff) / eff_min,
        "blue_xp_diff_per_min": float(blue_xp_diff) / eff_min,
        "blue_kills_diff": float(counters["blue_kills"] - counters["red_kills"]),
        "blue_barons_diff": float(counters["blue_barons"] - counters["red_barons"]),
        "blue_dragons_diff": float(counters["blue_dragons"] - counters["red_dragons"]),
        "blue_heralds_diff": float(counters["blue_heralds"] - counters["red_heralds"]),
        "blue_grubs_diff": float(counters["blue_grubs"] - counters["red_grubs"]),
        "blue_towers_diff": float(counters["blue_towers"] - counters["red_towers"]),
        "blue_inhibitors_diff": float(counters["blue_inhibitors"] - counters["red_inhibitors"]),
        "total_kills": float(counters["blue_kills"] + counters["red_kills"]),
    }


def extract_match_frames_dataset(
    match: Any,
    participants: list[Any],
    timeline: Any,
    stats_store: MatchupStatsStore,
    leave_one_out: bool = False,
) -> list[dict[str, Any]]:
    """Extract per-frame feature vectors, states, and binary labels (`blue_win`) for one match."""
    frames = list((timeline.frames_jsonb if hasattr(timeline, "frames_jsonb") else timeline.get("frames")) or [])
    events = list((timeline.events_jsonb if hasattr(timeline, "events_jsonb") else timeline.get("events")) or [])
    events.sort(key=lambda e: int(e.get("timestampMs") or 0))

    win_team = int(match.winning_team_id if hasattr(match, "winning_team_id") else match["winningTeamId"])
    duration_sec = int(match.game_duration if hasattr(match, "game_duration") else match["gameDuration"])
    blue_win = win_team == 100
    excl_blue_win = blue_win if leave_one_out else None
    excl_phase = duration_to_phase(duration_sec) if leave_one_out else None

    initial_wr, _ = stats_store.compute_initial_win_rate(participants, exclude_blue_win=excl_blue_win)
    pid_team = _participant_team_map(participants, timeline=timeline)
    counters = _empty_counters()
    ev_idx = 0

    rows: list[dict[str, Any]] = []
    for frame in frames:
        ts_ms = int(frame.get("timestampMs") if frame.get("timestampMs") is not None else int(frame.get("minute", 0)) * 60000)
        minute = int(frame.get("minute") if frame.get("minute") is not None else round(ts_ms / 60000))

        while ev_idx < len(events) and int(events[ev_idx].get("timestampMs") or 0) <= ts_ms:
            _apply_event(counters, events[ev_idx], pid_team)
            ev_idx += 1

        p_dict = frame.get("participants") or {}
        blue_cs = 0
        red_cs = 0
        blue_lvl = 0
        red_lvl = 0
        for pid_str, pf in p_dict.items():
            pid = int(pid_str)
            cs_val = int(pf.get("cs") or 0)
            lvl_val = int(pf.get("level") or 1)
            if pid_team.get(pid, 100 if pid <= 5 else 200) == 100:
                blue_cs += cs_val
                blue_lvl += lvl_val
            else:
                red_cs += cs_val
                red_lvl += lvl_val

        blue_gold_diff = float(frame.get("blueGoldDiff") or 0.0)
        blue_xp_diff = float(frame.get("blueXpDiff") or 0.0)
        blue_time_wr_diff, blue_scaling_diff = stats_store.compute_scaling_features(
            participants,
            minute=minute,
            exclude_blue_win=excl_blue_win,
            exclude_phase=excl_phase,
        )

        state = build_state_dict(
            minute=minute,
            initial_win_rate=initial_wr,
            blue_time_wr_diff=blue_time_wr_diff,
            blue_scaling_diff=blue_scaling_diff,
            blue_gold_diff=blue_gold_diff,
            blue_xp_diff=blue_xp_diff,
            blue_cs_diff=float(blue_cs - red_cs),
            blue_level_diff=float(blue_lvl - red_lvl),
            counters=counters,
        )
        rows.append(
            {
                "minute": minute,
                "timestampMs": ts_ms,
                "label": 1 if blue_win else 0,
                "state": state,
                "features": state_to_feature_vector(state),
            }
        )
    return rows


def _estimate_event_gold_swing(ev: dict[str, Any], pid_team: dict[int, int]) -> float:
    """Estimate instantaneous blue-minus-red gold swing granted directly by a major event."""
    ev_type = ev.get("type")
    if ev_type == "CHAMPION_KILL":
        killer_id = int(ev.get("killerId") or 0)
        team = pid_team.get(killer_id)
        assists = ev.get("assistingParticipantIds") or []
        bounty = 450.0 if assists else 300.0
        return bounty if team == 100 else (-bounty if team == 200 else 0.0)
    if ev_type == "ELITE_MONSTER_KILL":
        team = ev.get("killerTeamId")
        if team is None and ev.get("killerId") is not None:
            team = pid_team.get(int(ev["killerId"]))
        monster = str(ev.get("monsterType") or "").upper()
        reward = 1500.0 if monster == "BARON_NASHOR" else 250.0
        return reward if team == 100 else (-reward if team == 200 else 0.0)
    if ev_type == "BUILDING_KILL":
        lost_team = ev.get("teamId")
        killer_team = 100 if lost_team == 200 else (200 if lost_team == 100 else None)
        reward = 550.0 if str(ev.get("buildingType") or "").upper() == "TOWER_BUILDING" else 300.0
        return reward if killer_team == 100 else (-reward if killer_team == 200 else 0.0)
    return 0.0


def interpolate_state_at_timestamp(
    frame_rows: list[dict[str, Any]],
    events_sorted: list[dict[str, Any]],
    participants: list[Any],
    stats_store: MatchupStatsStore,
    initial_wr: float,
    timestamp_ms: int,
    up_to_event_index: int,
    gold_offset: float = 0.0,
    timeline: Any | None = None,
) -> dict[str, Any]:
    """Interpolate continuous gold/xp/cs/level between surrounding frames at an exact event timestamp."""
    if not frame_rows:
        return build_state_dict(0.0, initial_wr, 0.0, 0.0, gold_offset, 0.0, 0.0, 0.0, _empty_counters())

    prev_row = frame_rows[0]
    next_row = frame_rows[-1]
    for r in frame_rows:
        if r["timestampMs"] <= timestamp_ms:
            prev_row = r
        if r["timestampMs"] >= timestamp_ms:
            next_row = r
            break

    t0 = prev_row["timestampMs"]
    t1 = next_row["timestampMs"]
    alpha = 0.0 if t1 <= t0 else max(0.0, min(1.0, (timestamp_ms - t0) / (t1 - t0)))

    s0 = prev_row["state"]
    s1 = next_row["state"]
    minute = timestamp_ms / 60000.0

    gold_diff = s0["blue_gold_diff"] + alpha * (s1["blue_gold_diff"] - s0["blue_gold_diff"]) + gold_offset
    xp_diff = s0["blue_xp_diff"] + alpha * (s1["blue_xp_diff"] - s0["blue_xp_diff"])
    cs_diff = s0["blue_cs_diff"] + alpha * (s1["blue_cs_diff"] - s0["blue_cs_diff"])
    lvl_diff = s0["blue_level_diff"] + alpha * (s1["blue_level_diff"] - s0["blue_level_diff"])

    pid_team = _participant_team_map(participants, timeline=timeline)
    counters = _empty_counters()
    if up_to_event_index >= 0:
        for ev in events_sorted[: up_to_event_index + 1]:
            _apply_event(counters, ev, pid_team)

    blue_time_wr_diff, blue_scaling_diff = stats_store.compute_scaling_features(
        participants,
        minute=int(round(minute)),
    )
    return build_state_dict(
        minute=minute,
        initial_win_rate=initial_wr,
        blue_time_wr_diff=blue_time_wr_diff,
        blue_scaling_diff=blue_scaling_diff,
        blue_gold_diff=gold_diff,
        blue_xp_diff=xp_diff,
        blue_cs_diff=cs_diff,
        blue_level_diff=lvl_diff,
        counters=counters,
    )
