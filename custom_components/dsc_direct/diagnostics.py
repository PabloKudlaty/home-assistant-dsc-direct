"""Redacted diagnostics for DSC Direct config entries."""

from homeassistant.components.diagnostics import async_redact_data

from .api import snapshot_is_fresh

TO_REDACT = {"bridge_key", "host"}


async def async_get_config_entry_diagnostics(hass, entry):
    """Return useful bridge status without exporting credentials or alarm history."""
    feed = entry.runtime_data
    data = feed.data
    return {
        "config": async_redact_data(entry.data, TO_REDACT),
        "bridge": {
            "available": feed.last_update_success,
            "live": data.get("live"),
            "data_fresh": snapshot_is_fresh(data),
            "api_version": data.get("api_version", 1),
            "addon_version": data.get("addon_version"),
            "last_received": data.get("last_received"),
            "data_age_seconds": data.get("data_age_seconds"),
            "freshness_threshold_seconds": data.get("freshness_threshold_seconds"),
            "connection_uptime_seconds": data.get("connection_uptime_seconds"),
            "reconnect_count": data.get("reconnect_count"),
            "storage_problem": data.get("storage_problem"),
            "events_gap": data.get("events_gap"),
            "event_gap_count": feed.event_gap_count,
            "partitions": {
                partition: {
                    "name": info.get("name"),
                    "status": info.get("status"),
                    "fresh": info.get("fresh"),
                    "chime": info.get("chime"),
                }
                for partition, info in data.get("partitions", {}).items()
            },
            "features": data.get("features", {}),
            "zone_partitions": data.get("zone_partitions", {}),
            "bypassed": data.get("bypassed"),
            "bypass_code": data.get("bypass_code", False),
            "pgm_outputs": data.get("pgm_outputs", {}),
            "zone_types": data.get("zone_types", {}),
        },
    }
