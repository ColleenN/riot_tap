"""Offline tests for the apex_tier_max and norm_tier_max player caps."""

import pytest

from tap_riotapi.client import RiotAPIStream
from tap_riotapi.tap import TapRiotAPI

CONFIG = {
    "auth_token": "x",
    "following": {"na1": {"leagues": [{"name": "challenger"}, {"name": "diamond"}]}},
    "apex_tier_max": 3,
    "norm_tier_max": 5,
}


def raw_entry(puuid):
    """A ladder entry as the stream yields it, before post_process unwraps it."""
    return {"data": {"puuid": puuid, "leaguePoints": 0, "wins": 1, "losses": 1}}


@pytest.fixture
def fake_ladder(monkeypatch):
    """Each partition returns 4 players; records which partitions were requested."""
    requested = []

    def get_records(self, context):
        requested.append(context["tier"])
        for n in range(4):
            yield raw_entry(f"{context['tier']}-{n}")

    monkeypatch.setattr(RiotAPIStream, "get_records", get_records)
    return requested


def test_caps_are_applied_to_the_ladder_streams():
    tap = TapRiotAPI(config=CONFIG, validate_config=False)

    assert tap.streams["apex_ranked_ladder"].max_players == 3
    assert tap.streams["normal_ranked_ladder"].max_players == 5


def test_cap_stops_within_a_partition(fake_ladder):
    stream = TapRiotAPI(config=CONFIG, validate_config=False).streams["apex_ranked_ladder"]

    records = list(stream.get_records({"tier": "challenger"}))

    assert [r["data"]["puuid"] for r in records] == [
        "challenger-0",
        "challenger-1",
        "challenger-2",
    ]


def test_cap_spans_partitions_and_skips_requests_once_reached(fake_ladder):
    stream = TapRiotAPI(config=CONFIG, validate_config=False).streams["normal_ranked_ladder"]

    pulled = [
        r["data"]["puuid"]
        for division in ("I", "II", "III")
        for r in stream.get_records({"tier": "DIAMOND", "division": division})
    ]

    assert len(pulled) == 5
    assert fake_ladder == ["DIAMOND", "DIAMOND"]


def test_no_cap_configured(fake_ladder):
    config = {k: v for k, v in CONFIG.items() if not k.endswith("_tier_max")}
    stream = TapRiotAPI(config=config, validate_config=False).streams["apex_ranked_ladder"]

    assert len(list(stream.get_records({"tier": "challenger"}))) == 4


def test_sync_writes_at_most_the_cap(monkeypatch):
    stream = TapRiotAPI(config=CONFIG, validate_config=False).streams["normal_ranked_ladder"]
    stream.child_streams = []
    monkeypatch.setattr(
        stream,
        "request_records",
        lambda context: (raw_entry(f"{context['division']}-{n}") for n in range(4)),
    )
    written = []
    monkeypatch.setattr(stream, "_write_record_message", written.append)

    stream.sync()

    assert [r["puuid"] for r in written] == ["I-0", "I-1", "I-2", "I-3", "II-0"]
