"""Offline tests keeping per-match and per-player state from piling up."""

from datetime import datetime, timezone

import time_machine

from tap_riotapi.streams import (
    NormalTierRankedLadderMatchDetailStream,
    NormalTierRankedLadderMatchHistoryStream,
)
from tap_riotapi.tap import TapRiotAPI

NOW = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)
CONFIG = {"auth_token": "x", "following": {"na1": {"leagues": [{"name": "diamond"}]}}}
LADDER_CONTEXT = {
    "tier": "DIAMOND",
    "division": "I",
    "platform_routing_value": "na1",
    "region_routing_value": "americas",
}
PLAYER_CONTEXT = LADDER_CONTEXT | {"puuid": "p1", "lp": 40, "matches_played": 12}


def make_tap(state):
    return TapRiotAPI(config=CONFIG, state=state, validate_config=False)


@time_machine.travel(NOW, tick=False)
def test_old_match_partitions_are_dropped_on_load():
    tap = make_tap(
        {
            "bookmarks": {
                "normal_ranked_ladder": {"partitions": [{"context": LADDER_CONTEXT}]},
                "normal_ranked_ladder_match_history": {
                    "partitions": [{"context": PLAYER_CONTEXT}]
                },
                "normal_ranked_ladder_match_detail": {
                    "partitions": [{"context": PLAYER_CONTEXT | {"matchId": "NA1_1"}}]
                },
            }
        }
    )

    bookmarks = tap.state["bookmarks"]
    assert bookmarks["normal_ranked_ladder"]["partitions"] == [{"context": LADDER_CONTEXT}]
    assert "partitions" not in bookmarks["normal_ranked_ladder_match_history"]
    assert "partitions" not in bookmarks["normal_ranked_ladder_match_detail"]


@time_machine.travel(NOW, tick=False)
def test_match_detail_state_is_not_partitioned():
    tap = make_tap({})
    stream = NormalTierRankedLadderMatchDetailStream(tap=tap)

    for match_id in ("NA1_1", "NA1_2"):
        stream.get_context_state(PLAYER_CONTEXT | {"matchId": match_id})

    assert "partitions" not in tap.state["bookmarks"].get(stream.name, {})


@time_machine.travel(NOW, tick=False)
def test_match_history_state_is_keyed_by_player_only():
    tap = make_tap({})
    stream = NormalTierRankedLadderMatchHistoryStream(tap=tap)

    stream.get_context_state(PLAYER_CONTEXT)
    stream.get_context_state(PLAYER_CONTEXT | {"lp": 75, "matches_played": 13})

    assert tap.state["bookmarks"][stream.name]["partitions"] == [
        {"context": {"puuid": "p1"}}
    ]
