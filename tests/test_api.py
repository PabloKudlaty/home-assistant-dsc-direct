import importlib.util
import unittest
from pathlib import Path

API_PATH = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "dsc_direct"
    / "api.py"
)
SPEC = importlib.util.spec_from_file_location("dsc_direct_api", API_PATH)
API = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(API)


class BridgeContractTests(unittest.TestCase):
    def snapshot(self):
        return {
            "api_version": 1,
            "addon_version": "2.5.0",
            "boot": "0123456789abcdef0123",
            "seq": 1,
            "live": True,
            "data_fresh": True,
            "last_received": "2026-12-21 10:00:00 +0100",
            "freshness_threshold_seconds": 30,
            "events_gap": False,
            "storage_problem": False,
            "connection_uptime_seconds": 10,
            "reconnect_count": 1,
            "control": {"fresh": True},
            "actions": {},
            "zone_types": {"1": "door"},
            "items": {"connection": [True, "Połączenie EVL4"]},
            "events": [{"seq": 1, "message": "Connected"}],
        }

    def test_normalizes_only_expected_supervisor_host(self):
        self.assertEqual(API.normalize_host("LOCAL_DSC_DIRECT"), "local-dsc-direct")
        with self.assertRaisesRegex(ValueError, "invalid_host"):
            API.normalize_host("example.com")

    def test_validates_bridge_key_format(self):
        self.assertEqual(API.validate_key("a" * 32), "a" * 32)
        with self.assertRaisesRegex(ValueError, "invalid_key"):
            API.validate_key("too-short")

    def test_rejects_unsupported_or_malformed_snapshot(self):
        snapshot = self.snapshot()
        snapshot["api_version"] = 99
        with self.assertRaises(API.BridgeProtocolError):
            API.validate_snapshot(snapshot)

        snapshot = self.snapshot()
        snapshot["items"] = []
        with self.assertRaises(API.BridgeProtocolError):
            API.validate_snapshot(snapshot)

        snapshot = self.snapshot()
        snapshot["items"]["connection"][0] = {"unexpected": True}
        with self.assertRaises(API.BridgeProtocolError):
            API.validate_snapshot(snapshot)

        snapshot = self.snapshot()
        snapshot["events"][0]["seq"] = 2
        with self.assertRaises(API.BridgeProtocolError):
            API.validate_snapshot(snapshot)

        snapshot = self.snapshot()
        snapshot["zone_types"] = {"1": "unknown"}
        with self.assertRaises(API.BridgeProtocolError):
            API.validate_snapshot(snapshot)

        snapshot = self.snapshot()
        snapshot["reconnect_count"] = -1
        with self.assertRaises(API.BridgeProtocolError):
            API.validate_snapshot(snapshot)

    def test_freshness_prefers_explicit_data_signal(self):
        snapshot = self.snapshot()
        snapshot["data_fresh"] = False
        self.assertFalse(API.snapshot_is_fresh(snapshot))

        del snapshot["data_fresh"]
        self.assertTrue(API.snapshot_is_fresh(snapshot))
        snapshot["control"]["fresh"] = False
        self.assertFalse(API.snapshot_is_fresh(snapshot))

    def test_counts_only_missing_event_sequences(self):
        events = [{"seq": 4}, {"seq": 5}, {"seq": 8}]
        self.assertEqual(API.count_missing_sequences(2, events, 9), 4)
        self.assertEqual(API.count_missing_sequences(2, [], 2), 0)

    def test_counts_unique_zone_entities(self):
        items = {
            "l1_open": [False, "Door"],
            "l1_alarm": [False, "Door alarm"],
            "l12_tamper": [False, "Garage"],
            "fault_840": [False, "System fault"],
        }
        self.assertEqual(API.detected_zone_count(items), 2)

    def test_parses_addon_timestamp_with_timezone(self):
        parsed = API.parse_received_time("2026-12-21 10:00:00 +0100")
        self.assertEqual(parsed.utcoffset().total_seconds(), 3600)
        self.assertIsNone(API.parse_received_time(""))


if __name__ == "__main__":
    unittest.main()
