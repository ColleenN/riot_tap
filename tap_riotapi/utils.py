import csv
import gzip
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from singer_sdk.helpers.jsonpath import extract_jsonpath
from singer_sdk.singerlib import Message
from singer_sdk.io_base import SingerWriter
import typing as t

_logger = logging.getLogger(__name__)


def load_player_file(filepath: str | None) -> list[str]:
    if not filepath:
        return []
    with open(filepath, newline="") as f:
        return [f"{row[0]}#{row[1]}" for row in csv.reader(f)]


def load_player_json(source: dict | None) -> list[str]:
    """Riot IDs picked out of a JSON document by JSONPath.

    source["path"] is a JSON file, or a folder whose file with the last name
    in sort order is read. Files ending in .gz are gunzipped. Each expression
    in source["select"] must match string values.
    """
    if not source:
        return []
    path = Path(source["path"])
    if path.is_dir():
        files = sorted(p for p in path.iterdir() if p.is_file())
        if not files:
            raise FileNotFoundError(f"No player list files in {path}")
        path = files[-1]
    content = path.read_bytes()
    if path.suffix == ".gz":
        content = gzip.decompress(content)
    document = json.loads(content)
    return [
        value.strip()
        for expression in source["select"]
        for value in extract_jsonpath(expression, document)
        if isinstance(value, str) and value.strip()
    ]


def sanitize_riot_id(raw: str) -> tuple[str, str] | None:
    """Split a Riot ID into (game name, tagline), or None if either part is blank."""
    game_name, _, tag_line = raw.partition("#")
    game_name, tag_line = game_name.strip(), tag_line.strip()
    if not game_name or not tag_line:
        return None
    return game_name, tag_line


def flatten_config(config_dict: dict[str, dict[str, list]]) -> tuple:

    players = []
    apex_leagues = []
    reg_leagues = []
    for region, region_config_dict in config_dict.items():
        base = {"region": region}
        inline_players = region_config_dict.get("players", [])
        file_players = load_player_file(region_config_dict.get("player_list_file"))
        json_players = load_player_json(region_config_dict.get("player_list_json"))
        seen = set()
        for raw in inline_players + file_players + json_players:
            riot_id = sanitize_riot_id(raw)
            if riot_id is None:
                _logger.warning("Skipping malformed Riot ID %r (%s)", raw, region)
                continue
            game_name, tag_line = riot_id
            name = f"{game_name}#{tag_line}"
            if name.lower() not in seen:
                seen.add(name.lower())
                players.append(
                    base | {"name": name, "game_name": game_name, "tag_line": tag_line}
                )
        for item in region_config_dict.get("leagues", []):
            if item["name"] in APEX_TIERS:
                apex_leagues.append(item | base)
            elif item["name"] in NON_APEX_TIERS:
                reg_leagues.append(item | base)

    return players, apex_leagues, reg_leagues


# How far before start_date a resumed player's match history query can begin.
LOOKBACK_GRACE = timedelta(days=3)

PER_RUN_PARTITIONED_STREAM_SUFFIXES = ("_match_history", "_match_detail")

ROMAN_NUMERALS = {1: "I", 2: "II", 3: "III", 4: "IV"}
NON_APEX_TIERS = {"diamond", "emerald", "platinum", "gold", "silver", "bronze", "iron"}
APEX_TIERS = {"challenger", "grandmaster", "master"}

REGION_ROUTING_MAP = {
    "pbe": "americas",
    "na1": "americas",
    "br1": "americas",
    "la1": "americas",
    "la2": "americas",
    "jp1": "asia",
    "kr": "asia",
    "sg2": "sea",
    "tw2": "sea",
    "vn2": "sea",
    "oc1": "sea",
    "me1": "europe",
    "eun1": "europe",
    "euw1": "europe",
    "tr1": "europe",
    "ru": "europe",
    "esports": "esports",
}


class SeenMatches:
    """Match IDs already pulled, each with its game creation time in epoch ms.

    Kept as one opaque value in state (see default_encoding) so a deep merge
    of old and new state can't bring back pruned IDs.
    """

    def __init__(self, created_ms: dict[str, int] | None = None) -> None:
        self._created_ms = dict(created_ms or {})

    @classmethod
    def from_state(cls, raw: t.Any, fallback_ms: int) -> "SeenMatches":
        """Read the state value; IDs from before creation times were kept get fallback_ms."""
        if not raw:
            return cls()
        if isinstance(raw, str):
            raw = json.loads(raw)
        if isinstance(raw, dict):
            return cls({match_id: int(ms) for match_id, ms in raw.items()})
        return cls({match_id: fallback_ms for match_id in raw})

    def add(self, match_id: str, created_ms: int) -> None:
        self._created_ms[match_id] = created_ms

    def prune(self, cutoff: datetime) -> None:
        cutoff_ms = int(cutoff.timestamp() * 1000)
        self._created_ms = {
            match_id: ms for match_id, ms in self._created_ms.items() if ms >= cutoff_ms
        }

    def __contains__(self, match_id: object) -> bool:
        return match_id in self._created_ms

    def __len__(self) -> int:
        return len(self._created_ms)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SeenMatches):
            return NotImplemented
        return self._created_ms == other._created_ms

    def to_json(self) -> str:
        return json.dumps(self._created_ms, separators=(",", ":"))


def default_encoding(obj: t.Any) -> str:  # noqa: ANN401
    """Default JSON encoder.

    Args:
        obj: The object to encode.

    Returns:
        The encoded object.
    """
    if isinstance(obj, datetime):
        return obj.isoformat(sep="T")
    if isinstance(obj, SeenMatches):
        return obj.to_json()
    if isinstance(obj, set):
        return json.dumps(
            list(obj),
            default=default_encoding,
            separators=(",", ":")
        )
    return str(obj)


class MessageWriter(SingerWriter):


    def serialize_message(self, message: Message) -> str:  # noqa: PLR6301
        """Serialize a dictionary into a line of json.

        Args:
            message: A Singer message object.

        Returns:
            A string of serialized json.
        """
        value = json.dumps(
            message.to_dict(),
            default=default_encoding,
            separators=(",", ":")
        )
        return value