from datetime import datetime, timedelta, timezone

import time_machine

from tap_riotapi.tap import TapRiotAPI

NOW = datetime(2026, 12, 7, 18, 43, tzinfo=timezone.utc)
MIDNIGHT = datetime(2026, 12, 7, tzinfo=timezone.utc)


@time_machine.travel(NOW, tick=False)
def test_date_only_window_is_read_as_utc():
    start, end = TapRiotAPI._parse_time_range_config("2026-12-06", "2026-12-07")
    assert start == datetime(2026, 12, 6, tzinfo=timezone.utc)
    assert end == MIDNIGHT


@time_machine.travel(NOW, tick=False)
def test_offset_datetimes_are_kept():
    start, end = TapRiotAPI._parse_time_range_config(
        "2026-12-06T00:00:00+00:00", "2026-12-07T12:00:00Z"
    )
    assert start == datetime(2026, 12, 6, tzinfo=timezone.utc)
    assert end == datetime(2026, 12, 7, 12, tzinfo=timezone.utc)


@time_machine.travel(NOW, tick=False)
def test_missing_config_defaults_to_today():
    start, end = TapRiotAPI._parse_time_range_config(None, None)
    assert start == MIDNIGHT
    assert end == NOW


@time_machine.travel(NOW, tick=False)
def test_future_dates_fall_back_to_defaults():
    start, end = TapRiotAPI._parse_time_range_config("2026-12-09", "2026-12-10")
    assert start == MIDNIGHT
    assert end == NOW


@time_machine.travel(NOW, tick=False)
def test_end_before_start_is_pushed_an_hour_past_start():
    start, end = TapRiotAPI._parse_time_range_config("2026-12-06", "2026-12-05")
    assert end == start + timedelta(hours=1)
