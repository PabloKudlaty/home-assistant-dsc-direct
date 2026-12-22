"""Validation helpers for the local DSC Direct bridge contract."""

import re
from typing import Any

DOMAIN = "dsc_direct"
SUPPORTED_API_VERSIONS = {2}
HOST_PATTERN = re.compile(r"(?:[0-9a-f]{8}|local)-dsc-direct")
KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]{32,128}")
KEYPAD_PATTERN = re.compile(r"[0-9*#FAPabcde<>]{1,6}")
ZONE_TYPES = {"door", "motion", "smoke", "glass_break", "water", "other"}
ALARM_STATUSES = {
    "disarmed",
    "arming",
    "pending",
    "armed_away",
    "armed_home",
    "armed_night",
    "triggered",
}
FEATURES = ("arming", "disarming", "keypad", "bypass", "chime", "pgm")
LED_STATES = {"on", "off", "flash"}


class BridgeError(ValueError):
    """Base error for bridge communication and contract failures."""


class BridgeAuthenticationError(BridgeError):
    """The bridge rejected the configured key."""


class BridgeProtocolError(BridgeError):
    """The bridge response does not match a supported contract."""


def normalize_host(host: Any) -> str:
    """Normalize and validate a Supervisor bridge hostname."""
    if not isinstance(host, str):
        raise ValueError("invalid_host")
    normalized = host.lower().strip().replace("_", "-")
    if not HOST_PATTERN.fullmatch(normalized):
        raise ValueError("invalid_host")
    return normalized


def validate_key(key: Any) -> str:
    """Validate bridge-key syntax without exposing its value."""
    if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
        raise ValueError("invalid_key")
    return key


def validate_snapshot(data: Any) -> dict[str, Any]:
    """Validate the snapshot's envelope before entities consume it."""
    if not isinstance(data, dict):
        raise BridgeProtocolError("snapshot_not_object")

    api_version = data.get("api_version", 1)
    if type(api_version) is not int or api_version not in SUPPORTED_API_VERSIONS:
        raise BridgeProtocolError("unsupported_api_version")

    if (
        not isinstance(data.get("boot"), str)
        or not data["boot"]
        or type(data.get("seq")) is not int
        or data["seq"] < 0
        or not isinstance(data.get("live"), bool)
        or not isinstance(data.get("actions"), dict)
    ):
        raise BridgeProtocolError("invalid_snapshot_metadata")

    if "data_fresh" in data and not isinstance(data["data_fresh"], bool):
        raise BridgeProtocolError("invalid_freshness")
    if "last_received" in data and not isinstance(data["last_received"], str):
        raise BridgeProtocolError("invalid_last_received")
    if "freshness_threshold_seconds" in data and (
        type(data["freshness_threshold_seconds"]) is not int or data["freshness_threshold_seconds"] <= 0
    ):
        raise BridgeProtocolError("invalid_freshness_threshold")
    if "events_gap" in data and not isinstance(data["events_gap"], bool):
        raise BridgeProtocolError("invalid_events_gap")
    if "storage_problem" in data and not isinstance(data["storage_problem"], bool):
        raise BridgeProtocolError("invalid_storage_problem")
    for metric in ("connection_uptime_seconds", "reconnect_count"):
        if metric in data and (type(data[metric]) is not int or data[metric] < 0):
            raise BridgeProtocolError(f"invalid_{metric}")
    _validate_control(data)

    items = data.get("items")
    if not isinstance(items, dict) or "connection" not in items:
        raise BridgeProtocolError("invalid_items")
    for key, item in items.items():
        if (
            not isinstance(key, str)
            or not isinstance(item, (list, tuple))
            or len(item) != 2
            or not isinstance(item[1], str)
            or (item[0] is not None and not isinstance(item[0], (bool, int, float, str)))
        ):
            raise BridgeProtocolError("invalid_item")

    events = data.get("events")
    if not isinstance(events, list):
        raise BridgeProtocolError("invalid_events")
    previous_sequence = 0
    for event in events:
        if (
            not isinstance(event, dict)
            or type(event.get("seq")) is not int
            or event["seq"] <= previous_sequence
            or event["seq"] > data["seq"]
            or not isinstance(event.get("message"), str)
        ):
            raise BridgeProtocolError("invalid_event")
        previous_sequence = event["seq"]

    if "addon_version" in data and not isinstance(data["addon_version"], str):
        raise BridgeProtocolError("invalid_addon_version")
    zone_types = data.get("zone_types", {})
    if not isinstance(zone_types, dict) or any(
        not isinstance(zone, str)
        or not re.fullmatch(r"[1-9][0-9]?", zone)
        or not 1 <= int(zone) <= 64
        or not isinstance(kind, str)
        or kind not in ZONE_TYPES
        for zone, kind in zone_types.items()
    ):
        raise BridgeProtocolError("invalid_zone_types")
    return data


def _is_zone(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[1-9][0-9]?", value)) and int(value) <= 64


def _is_partition(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[1-8]", value))


def _optional(value: Any, kind: type) -> bool:
    return value is None or isinstance(value, kind)


def _validate_control(data: dict[str, Any]) -> None:
    """Validate the per-partition control block introduced in API v2."""
    partitions = data.get("partitions")
    if not isinstance(partitions, dict):
        raise BridgeProtocolError("invalid_partitions")
    for partition, info in partitions.items():
        if (
            not _is_partition(partition)
            or not isinstance(info, dict)
            or not isinstance(info.get("name"), str)
            or not info["name"]
            or not isinstance(info.get("fresh"), bool)
            or (info.get("status") is not None and info["status"] not in ALARM_STATUSES)
            or not _optional(info.get("chime"), bool)
            or not _optional(info.get("arm_token"), str)
            or not _optional(info.get("disarm_token"), str)
        ):
            raise BridgeProtocolError("invalid_partition")

    features = data.get("features")
    if not isinstance(features, dict) or any(
        name not in FEATURES or not isinstance(enabled, bool) for name, enabled in features.items()
    ):
        raise BridgeProtocolError("invalid_features")
    if type(data.get("digits")) is not int or data["digits"] not in (0, 4, 6):
        raise BridgeProtocolError("invalid_digits")

    zone_partitions = data.get("zone_partitions")
    if not isinstance(zone_partitions, dict) or any(
        not _is_zone(zone) or not _is_partition(partition) for zone, partition in zone_partitions.items()
    ):
        raise BridgeProtocolError("invalid_zone_partitions")
    bypassed = data.get("bypassed")
    if bypassed is not None and (not isinstance(bypassed, list) or not all(_is_zone(zone) for zone in bypassed)):
        raise BridgeProtocolError("invalid_bypassed")
    if not isinstance(data.get("bypass_code", False), bool):
        raise BridgeProtocolError("invalid_bypass_code")
    outputs = data.get("pgm_outputs")
    if not isinstance(outputs, dict) or any(
        not isinstance(output, str) or not re.fullmatch(r"[1-4]", output) or not isinstance(name, str) or not name
        for output, name in outputs.items()
    ):
        raise BridgeProtocolError("invalid_pgm_outputs")
    leds = data.get("keypad_leds")
    if not isinstance(leds, dict) or any(
        not isinstance(name, str) or value not in LED_STATES for name, value in leds.items()
    ):
        raise BridgeProtocolError("invalid_keypad_leds")


def snapshot_is_fresh(data: dict[str, Any]) -> bool:
    """Use one freshness signal: recent TPI data, falling back to an active session."""
    if isinstance(data.get("data_fresh"), bool):
        return data["data_fresh"]
    return data.get("live") is True


def item_partition(key: str, data: dict[str, Any]) -> str | None:
    """Return the described partition (apartment) an item belongs to, if any."""
    partition = None
    if match := re.fullmatch(r"p([1-8])(?:_(?:arm|disarm))?", key):
        partition = match.group(1)
    elif match := re.fullmatch(r"l([1-9][0-9]?)_[a-z]+", key):
        partition = data.get("zone_partitions", {}).get(match.group(1))
    elif match := re.fullmatch(r"fault_[0-9]+_([1-8])", key):
        partition = match.group(1)
    return partition if partition in data.get("partitions", {}) else None


def layout_signature(data: dict[str, Any]) -> tuple:
    """Values that decide which devices and entities exist; a change requires a reload."""
    return (
        tuple(sorted((p, info["name"]) for p, info in data.get("partitions", {}).items())),
        tuple(sorted(data.get("zone_partitions", {}).items())),
        tuple(sorted(data.get("pgm_outputs", {}).items())),
        tuple(sorted(name for name, on in data.get("features", {}).items() if on)),
    )


def alarm_in_progress(data: dict[str, Any]) -> bool:
    """An alarm, an exit/entry delay or a zone still reporting an alarm."""
    return any(
        info.get("status") in ("arming", "pending", "triggered") for info in data.get("partitions", {}).values()
    ) or any(item[0] is True and re.fullmatch(r"l[0-9]+_alarm", key) for key, item in data.get("items", {}).items())


def count_missing_sequences(previous_sequence: int, events: list, latest_sequence: int) -> int:
    """Count event sequence numbers absent between the saved cursor and snapshot."""
    expected = previous_sequence + 1
    missing = 0
    for event in events:
        sequence = event["seq"]
        if sequence < expected:
            continue
        missing += sequence - expected
        expected = sequence + 1
    if latest_sequence >= expected:
        missing += latest_sequence - expected + 1
    return missing


def detected_zone_count(items: dict) -> int:
    """Count unique numbered zone entities in the bridge snapshot."""
    zones = {
        key.partition("_")[0]
        for key in items
        if isinstance(key, str) and "_" in key and re.fullmatch(r"l[1-9][0-9]*", key.partition("_")[0])
    }
    return len(zones)


def parse_received_time(value: str):
    """Parse the add-on's local timestamp including its UTC offset."""
    from datetime import datetime

    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S %z")
    except ValueError:
        return None
