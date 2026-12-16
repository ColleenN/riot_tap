"""RiotAPI tap class."""
from __future__ import annotations

from datetime import timedelta, timezone

from singer_sdk.exceptions import ConfigValidationError
from singer_sdk import Tap
from singer_sdk import typing as th  # JSON schema typing helpers

from tap_riotapi import streams
from tap_riotapi.client import RiotAPIStream
from tap_riotapi.rate_limiting import RateLimitState
from tap_riotapi.streams.mixins.tft_endpts import PlayerCap
from tap_riotapi.utils import *


class TapRiotAPI(Tap):
    """RiotAPI tap class."""

    message_writer_class = MessageWriter

    def __init__(self, **kwargs) -> None:

        super().__init__(**kwargs)

        self.initial_timestamp, self.end_timestamp = self._parse_time_range_config(
            self.config.get("start_date", None),
            self.config.get("end_date", None),
        )
        self.prune_state()

    def prune_state(self) -> None:
        """Prune state to remove old entries."""
        self.state["match_detail_set"].prune(self.initial_timestamp - LOOKBACK_GRACE)
        for item in self.state["player_match_history_state"].values():
            if "last_processed" in item and item["last_processed"] < self.initial_timestamp:
                del item["last_processed"]

    def load_state(self, state: dict[str, t.Any]) -> None:
        super().load_state(state)

        self._drop_stale_partitions()

        if not "rate_limits" in self.state:
            self.state["rate_limits"] = RateLimitState()

        self.state["player_match_history_state"] = state.get(
            "player_match_history_state", {}
        )
        for item in self.state["player_match_history_state"].values():
            if "last_processed" in item:
                item["last_processed"] = datetime.fromisoformat(item["last_processed"])

        self.state["match_detail_set"] = SeenMatches.from_state(
            state.get("match_detail_set"),
            fallback_ms=int(datetime.now(timezone.utc).timestamp() * 1000),
        )

    def _drop_stale_partitions(self) -> None:
        """Drop per-player and per-match partitions left from earlier runs.

        Progress carried between runs lives in player_match_history_state and
        match_detail_set.
        """
        for stream_id, bookmark in self.state.get("bookmarks", {}).items():
            if stream_id.endswith(PER_RUN_PARTITIONED_STREAM_SUFFIXES):
                bookmark.pop("partitions", None)

    @staticmethod
    def _parse_config_datetime(value: str | None) -> datetime | None:
        """Parse an ISO date or datetime, reading naive values as UTC."""
        if not value:
            return None
        parsed = datetime.fromisoformat(value)
        if not parsed.tzinfo:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    @classmethod
    def _parse_time_range_config(cls, start_config: str | None, end_config: str | None):
        now = datetime.now(timezone.utc)

        init_datetime = cls._parse_config_datetime(start_config)
        if not init_datetime or init_datetime > now:
            init_datetime = now.replace(hour=0, minute=0, second=0, microsecond=0)

        end_datetime = cls._parse_config_datetime(end_config)
        if not end_datetime or end_datetime > now:
            end_datetime = now

        if end_datetime < init_datetime:
            end_datetime = init_datetime + timedelta(hours=1)

        return init_datetime, end_datetime

    name = "tap-riotapi"

    config_jsonschema = th.PropertiesList(
        th.Property(
            "auth_token",
            th.StringType,
            required=True,
            secret=True,  # Flag config as protected.
            title="Auth Token",
            description="The token to authenticate against the API service",
        ),
        th.Property("following", th.ObjectType(), required=True),
        th.Property("start_date", th.DateType, required=False),
        th.Property("apex_tier_max", th.IntegerType, required=False),
        th.Property("norm_tier_max", th.IntegerType, required=False),
        th.Property("total_tier_max", th.IntegerType, required=False),
    ).to_dict()

    def _player_cap(self, setting: str) -> tuple[PlayerCap, ...]:
        limit = self.config.get(setting)
        return () if limit is None else (PlayerCap(setting, limit),)

    def discover_streams(self) -> list[RiotAPIStream]:
        """Return a list of discovered streams.

        Returns:
            A list of discovered streams.
        """
        stream_types = []

        if not "following" in self.config:
            raise ConfigValidationError("No streams configured!")

        player_config, apex_league_config, reg_league_config = flatten_config(
            self.config["following"]
        )

        if player_config:
            stream_types.extend(streams.TFT_PLAYER_STREAMS)

        if apex_league_config:
            stream_types.extend(streams.APEX_TIER_STREAMS)

        if reg_league_config:
            stream_types.extend(streams.NORMAL_TIER_STREAMS)

        if not stream_types:
            raise ConfigValidationError("No streams configured!")

        apex_cap = self._player_cap("apex_tier_max")
        norm_cap = self._player_cap("norm_tier_max")
        total_cap = self._player_cap("total_tier_max")

        stream_list = []
        for stream_class in stream_types:
            stream_obj = stream_class(tap=self)
            if stream_class == streams.ApexTierRankedLadderStream:
                stream_obj.player_caps = apex_cap + total_cap
            if stream_class == streams.NormalTierRankedLadderStream:
                stream_obj.player_caps = norm_cap + total_cap
            stream_list.append(stream_obj)

        return stream_list


if __name__ == "__main__":
    TapRiotAPI.cli()
