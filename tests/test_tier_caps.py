"""Offline tests for the apex_tier_max, norm_tier_max and total_tier_max player caps."""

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


def caps(tap, stream_name):
    return {cap.name: cap.limit for cap in tap.streams[stream_name].player_caps}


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

    assert caps(tap, "apex_ranked_ladder") == {"apex_tier_max": 3}
    assert caps(tap, "normal_ranked_ladder") == {"norm_tier_max": 5}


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


@pytest.mark.parametrize(
    ("limits", "expected_apex", "expected_norm"),
    [
        pytest.param({"total_tier_max": 6}, 4, 2, id="normal-fills-what-apex-leaves"),
        pytest.param({"total_tier_max": 3}, 3, 0, id="apex-uses-it-all"),
        pytest.param({"total_tier_max": 6, "apex_tier_max": 2}, 2, 4, id="apex-cap-first"),
        pytest.param({"total_tier_max": 9, "norm_tier_max": 1}, 4, 1, id="normal-cap-first"),
    ],
)
def test_total_cap_is_shared_by_both_ladders(
    monkeypatch, limits, expected_apex, expected_norm
):
    config = {k: v for k, v in CONFIG.items() if not k.endswith("_tier_max")} | limits
    tap = TapRiotAPI(config=config, validate_config=False)
    written = {}
    for name in ("apex_ranked_ladder", "normal_ranked_ladder"):
        stream = tap.streams[name]
        stream.child_streams = []
        monkeypatch.setattr(
            stream,
            "request_records",
            lambda context: (raw_entry(f"{context['tier']}-{n}") for n in range(4)),
        )
        written[name] = []
        monkeypatch.setattr(stream, "_write_record_message", written[name].append)

    tap.sync_all()

    assert len(written["apex_ranked_ladder"]) == expected_apex
    assert len(written["normal_ranked_ladder"]) == expected_norm
