"""Bayesian-smoothed lane matchup & 3-phase champion scaling statistics with Leave-One-Match-Out."""
from __future__ import annotations

from collections import defaultdict
from typing import Any

STANDARD_POSITIONS = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
PHASES = ("early", "mid", "late")


def duration_to_phase(duration_sec: int) -> str:
    """Map match duration in seconds to `early` (<25m), `mid` (25-32m), or `late` (>=33m)."""
    if duration_sec < 1500:
        return "early"
    if duration_sec < 1980:
        return "mid"
    return "late"


def minute_to_phase(minute: int) -> str:
    """Map current in-game minute to `early` (<25), `mid` (25-32), or `late` (>=33)."""
    if minute < 25:
        return "early"
    if minute < 33:
        return "mid"
    return "late"


class MatchupStatsStore:
    """Stores aggregated lane matchup and 3-phase champion winrates with Leave-One-Match-Out support."""

    def __init__(self, prior_weight: float = 6.0):
        self.prior_weight = float(prior_weight)
        # (position, c_low, c_high) -> [c_low_wins, games]
        self.matchup_counts: dict[tuple[str, int, int], list[int]] = defaultdict(lambda: [0, 0])
        # (champion_id, phase) -> [wins, games]
        self.phase_counts: dict[tuple[int, str], list[int]] = defaultdict(lambda: [0, 0])

    def add_match(self, participants: list[Any], duration_sec: int) -> None:
        """Accumulate a single completed match into matchup and phase winrate tables."""
        phase = duration_to_phase(int(duration_sec or 0))
        by_team_pos: dict[tuple[int, str], Any] = {}

        for p in participants:
            team_id = int(p.team_id if hasattr(p, "team_id") else p["teamId"])
            pos = str((p.team_position if hasattr(p, "team_position") else p.get("teamPosition")) or "").upper()
            champ_id = int(p.champion_id if hasattr(p, "champion_id") else p["championId"])
            win = bool(p.win if hasattr(p, "win") else p["win"])

            rec = self.phase_counts[(champ_id, phase)]
            rec[1] += 1
            if win:
                rec[0] += 1

            if pos in STANDARD_POSITIONS:
                by_team_pos[(team_id, pos)] = (champ_id, win)

        for pos in STANDARD_POSITIONS:
            blue = by_team_pos.get((100, pos))
            red = by_team_pos.get((200, pos))
            if not blue or not red:
                continue
            b_champ, b_win = blue
            r_champ, _ = red
            if b_champ == r_champ:
                key = (pos, b_champ, r_champ)
                rec = self.matchup_counts[key]
                rec[1] += 1
                continue
            c_low, c_high = (b_champ, r_champ) if b_champ < r_champ else (r_champ, b_champ)
            low_won = b_win if b_champ < r_champ else (not b_win)
            rec = self.matchup_counts[(pos, c_low, c_high)]
            rec[1] += 1
            if low_won:
                rec[0] += 1

    def lane_matchup_win_rate(
        self,
        position: str,
        blue_champ: int,
        red_champ: int,
        exclude_blue_win: bool | None = None,
    ) -> tuple[float, int]:
        """Return Bayesian-smoothed blue win rate (0..1) and effective sample count for a lane matchup."""
        pos = position.upper()
        if blue_champ == red_champ:
            rec = self.matchup_counts.get((pos, blue_champ, red_champ), [0, 0])
            eff_games = max(0, rec[1] - (1 if exclude_blue_win is not None and rec[1] > 0 else 0))
            return 0.5, eff_games

        c_low, c_high = (blue_champ, red_champ) if blue_champ < red_champ else (red_champ, blue_champ)
        rec = self.matchup_counts.get((pos, c_low, c_high), [0, 0])
        low_wins, games = rec[0], rec[1]
        blue_wins = low_wins if blue_champ < red_champ else (games - low_wins)

        if exclude_blue_win is not None and games > 0:
            games = max(0, games - 1)
            if exclude_blue_win:
                blue_wins = max(0, blue_wins - 1)

        prior = self.prior_weight
        wr = (blue_wins + 0.5 * prior) / (games + prior)
        return float(wr), int(games)

    def champion_phase_win_rate(
        self,
        champ_id: int,
        phase: str,
        exclude_win: bool | None = None,
    ) -> float:
        """Return Bayesian-smoothed champion win rate in `early`/`mid`/`late`, optionally excluding 1 game."""
        rec = self.phase_counts.get((int(champ_id), phase), [0, 0])
        wins, games = rec[0], rec[1]
        if exclude_win is not None and games > 0:
            games = max(0, games - 1)
            if exclude_win:
                wins = max(0, wins - 1)
        prior = self.prior_weight
        return float((wins + 0.5 * prior) / (games + prior))

    def compute_initial_win_rate(
        self,
        participants: list[Any],
        exclude_blue_win: bool | None = None,
    ) -> tuple[float, list[dict[str, Any]]]:
        """Compute average pre-game lane matchup win rate (0..1) and per-lane breakdown."""
        by_team_pos: dict[tuple[int, str], int] = {}
        for p in participants:
            team_id = int(p.team_id if hasattr(p, "team_id") else p["teamId"])
            pos = str((p.team_position if hasattr(p, "team_position") else p.get("teamPosition")) or "").upper()
            champ_id = int(p.champion_id if hasattr(p, "champion_id") else p["championId"])
            if pos in STANDARD_POSITIONS:
                by_team_pos[(team_id, pos)] = champ_id

        lane_matchups: list[dict[str, Any]] = []
        wrs: list[float] = []
        for pos in STANDARD_POSITIONS:
            b_champ = by_team_pos.get((100, pos))
            r_champ = by_team_pos.get((200, pos))
            if b_champ is None or r_champ is None:
                continue
            wr, games = self.lane_matchup_win_rate(pos, b_champ, r_champ, exclude_blue_win=exclude_blue_win)
            wrs.append(wr)
            lane_matchups.append(
                {
                    "position": pos,
                    "blueChampionId": b_champ,
                    "redChampionId": r_champ,
                    "blueWinRate": round(wr * 100.0, 1),
                    "games": games,
                }
            )

        avg_wr = float(sum(wrs) / len(wrs)) if wrs else 0.5
        return avg_wr, lane_matchups

    def compute_scaling_features(
        self,
        participants: list[Any],
        minute: int,
        exclude_blue_win: bool | None = None,
        exclude_phase: str | None = None,
    ) -> tuple[float, float]:
        """Return `(blue_time_wr_diff, blue_scaling_diff)` using 3-phase scaling curves."""
        cur_phase = minute_to_phase(int(minute))
        blue_cur: list[float] = []
        red_cur: list[float] = []
        blue_slope: list[float] = []
        red_slope: list[float] = []

        for p in participants:
            team_id = int(p.team_id if hasattr(p, "team_id") else p["teamId"])
            champ_id = int(p.champion_id if hasattr(p, "champion_id") else p["championId"])
            excl_for_p = None
            if exclude_blue_win is not None:
                excl_for_p = exclude_blue_win if team_id == 100 else (not exclude_blue_win)

            cur_wr = self.champion_phase_win_rate(
                champ_id,
                cur_phase,
                exclude_win=excl_for_p if cur_phase == exclude_phase else None,
            )
            early_wr = self.champion_phase_win_rate(
                champ_id,
                "early",
                exclude_win=excl_for_p if exclude_phase == "early" else None,
            )
            late_wr = self.champion_phase_win_rate(
                champ_id,
                "late",
                exclude_win=excl_for_p if exclude_phase == "late" else None,
            )
            slope = late_wr - early_wr

            if team_id == 100:
                blue_cur.append(cur_wr)
                blue_slope.append(slope)
            else:
                red_cur.append(cur_wr)
                red_slope.append(slope)

        blue_cur_avg = sum(blue_cur) / len(blue_cur) if blue_cur else 0.5
        red_cur_avg = sum(red_cur) / len(red_cur) if red_cur else 0.5
        blue_slope_avg = sum(blue_slope) / len(blue_slope) if blue_slope else 0.0
        red_slope_avg = sum(red_slope) / len(red_slope) if red_slope else 0.0

        return float(blue_cur_avg - red_cur_avg), float(blue_slope_avg - red_slope_avg)

    def to_dict(self) -> dict[str, Any]:
        return {
            "prior_weight": self.prior_weight,
            "matchup_counts": {f"{p}|{c1}|{c2}": v for (p, c1, c2), v in self.matchup_counts.items()},
            "phase_counts": {f"{cid}|{ph}": v for (cid, ph), v in self.phase_counts.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MatchupStatsStore":
        store = cls(prior_weight=float(data.get("prior_weight", 6.0)))
        for k, v in (data.get("matchup_counts") or {}).items():
            pos, c1, c2 = k.split("|")
            store.matchup_counts[(pos, int(c1), int(c2))] = [int(v[0]), int(v[1])]
        for k, v in (data.get("phase_counts") or {}).items():
            cid, ph = k.split("|")
            store.phase_counts[(int(cid), ph)] = [int(v[0]), int(v[1])]
        return store
