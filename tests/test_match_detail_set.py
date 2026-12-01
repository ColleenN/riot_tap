"""Offline tests for the seen-match record kept in tap state."""

import json
from datetime import datetime, timezone

import time_machine

from tap_riotapi.streams import TFTPlayerMatchDetailStream
from tap_riotapi.tap import TapRiotAPI
from tap_riotapi.utils import SeenMatches, default_encoding

NOW = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)
NOW_MS = int(NOW.timestamp() * 1000)
DAY_MS = 24 * 60 * 60 * 1000
CONFIG = {"auth_token": "x", "following": {"pbe": {"players": ["Someone#PBE"]}}}


def make_tap(state):
    return TapRiotAPI(config=CONFIG, state=state, validate_config=False)


@time_machine.travel(NOW, tick=False)
def test_legacy_id_list_is_kept_for_the_current_window():
    tap = make_tap({"match_detail_set": json.dumps(["PBE1_1", "PBE1_2"])})

    assert "PBE1_1" in tap.state["match_detail_set"]
    assert "PBE1_2" in tap.state["match_detail_set"]


@time_machine.travel(NOW, tick=False)
def test_ids_older_than_the_window_are_pruned_on_load():
    created = {
        "PBE1_today": NOW_MS - 1000,
        "PBE1_two_days_ago": NOW_MS - 2 * DAY_MS,
        "PBE1_last_week": NOW_MS - 7 * DAY_MS,
    }
    tap = make_tap({"match_detail_set": json.dumps(created)})

    seen = tap.state["match_detail_set"]
    assert "PBE1_today" in seen
    assert "PBE1_two_days_ago" in seen
    assert "PBE1_last_week" not in seen


@time_machine.travel(NOW, tick=False)
def test_no_saved_matches():
    tap = make_tap({})

    assert len(tap.state["match_detail_set"]) == 0


@time_machine.travel(NOW, tick=False)
def test_detail_records_are_saved_with_their_creation_time():
    tap = make_tap({})
    stream = TFTPlayerMatchDetailStream(tap=tap)

    stream._increment_stream_state(
        {"info": {"gameCreation": NOW_MS - 5000}}, context={"matchId": "PBE1_9"}
    )

    assert json.loads(default_encoding(tap.state["match_detail_set"])) == {
        "PBE1_9": NOW_MS - 5000
    }


def test_state_value_round_trips_as_one_json_string():
    seen = SeenMatches({"PBE1_1": 123})
    encoded = default_encoding(seen)

    assert isinstance(encoded, str)
    assert SeenMatches.from_state(encoded, fallback_ms=0) == seen
