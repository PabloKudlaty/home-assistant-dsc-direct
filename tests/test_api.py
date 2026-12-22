import importlib.util
import unittest
from pathlib import Path

API_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "dsc_direct" / "api.py"
SPEC = importlib.util.spec_from_file_location("dsc_direct_api", API_PATH)
API = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(API)


class BridgeContractTests(unittest.TestCase):
    def snapshot(self):
        return {
            "api_version": 2,
            "addon_version": "3.0.0",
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
            "partitions": {
                "1": {
                    "name": "Mieszkanie 1",
                    "fresh": True,
                    "status": "disarmed",
                    "chime": None,
                    "arm_token": "t",
                    "disarm_token": None,
                },
                "2": {
                    "name": "Mieszkanie 2",
                    "fresh": True,
                    "status": "armed_night",
                    "chime": True,
                    "arm_token": None,
                    "disarm_token": "t",
                },
            },
            "features": {"arming": True, "keypad": True, "bypass": False},
            "digits": 4,
            "zone_partitions": {"1": "1", "5": "2", "7": "3"},
            "bypassed": ["5"],
            "pgm_outputs": {"1": "Brama"},
            "keypad_leds": {"ready": "on", "trouble": "flash"},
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
        self.assertIs(API.validate_snapshot(self.snapshot())["digits"], 4)
        mutations = [
            lambda s: s.update(api_version=1),
            lambda s: s.update(api_version=99),
            lambda s: s.update(items=[]),
            lambda s: s["items"]["connection"].__setitem__(0, {"unexpected": True}),
            lambda s: s["events"][0].update(seq=2),
            lambda s: s.update(zone_types={"1": "unknown"}),
            lambda s: s.update(reconnect_count=-1),
            lambda s: s.pop("partitions"),
            lambda s: s["partitions"].update({"9": {"name": "X", "fresh": True}}),
            lambda s: s["partitions"]["1"].update(status="armed_vacation"),
            lambda s: s["partitions"]["1"].update(chime="yes"),
            lambda s: s.update(features={"panic": True}),
            lambda s: s.update(digits=5),
            lambda s: s.update(zone_partitions={"65": "1"}),
            lambda s: s.update(zone_partitions={"1": "9"}),
            lambda s: s.update(bypassed=["0"]),
            lambda s: s.update(bypass_code="yes"),
            lambda s: s.update(pgm_outputs={"5": "Brama"}),
            lambda s: s.update(keypad_leds={"ready": "blink"}),
        ]
        for index, mutate in enumerate(mutations):
            snapshot = self.snapshot()
            mutate(snapshot)
            with self.subTest(index=index), self.assertRaises(API.BridgeProtocolError):
                API.validate_snapshot(snapshot)

        snapshot = self.snapshot()
        snapshot["bypassed"] = None
        self.assertIsNone(API.validate_snapshot(snapshot)["bypassed"])

    def test_freshness_prefers_explicit_data_signal(self):
        snapshot = self.snapshot()
        snapshot["data_fresh"] = False
        self.assertFalse(API.snapshot_is_fresh(snapshot))

        del snapshot["data_fresh"]
        self.assertTrue(API.snapshot_is_fresh(snapshot))
        snapshot["live"] = False
        self.assertFalse(API.snapshot_is_fresh(snapshot))

    def test_assigns_items_to_described_apartments(self):
        data = self.snapshot()
        self.assertEqual(API.item_partition("p2", data), "2")
        self.assertEqual(API.item_partition("p1_disarm", data), "1")
        self.assertEqual(API.item_partition("l5_open", data), "2")
        self.assertEqual(API.item_partition("l1_tamper", data), "1")
        self.assertEqual(API.item_partition("fault_840_1", data), "1")
        # Zone 7 belongs to an undescribed partition; zone 9 has no assignment.
        self.assertIsNone(API.item_partition("l7_open", data))
        self.assertIsNone(API.item_partition("l9_open", data))
        self.assertIsNone(API.item_partition("p3", data))
        self.assertIsNone(API.item_partition("connection", data))
        self.assertIsNone(API.item_partition("fault_802", data))

    def test_layout_signature_tracks_devices_and_features(self):
        data = self.snapshot()
        signature = API.layout_signature(data)
        data["partitions"]["1"]["status"] = "armed_away"
        data["bypassed"] = []
        self.assertEqual(API.layout_signature(data), signature)
        for change in (
            lambda s: s["partitions"]["1"].update(name="Lokal 1"),
            lambda s: s["zone_partitions"].update({"9": "1"}),
            lambda s: s["features"].update(bypass=True),
            lambda s: s["pgm_outputs"].update({"2": "Garaż"}),
        ):
            changed = self.snapshot()
            change(changed)
            self.assertNotEqual(API.layout_signature(changed), signature)

    def test_detects_alarm_in_progress(self):
        self.assertFalse(API.alarm_in_progress(self.snapshot()))
        for change in (
            lambda s: s["partitions"]["2"].update(status="triggered"),
            lambda s: s["partitions"]["1"].update(status="pending"),
            lambda s: s["items"].update({"l9_alarm": [True, "Alarm"]}),
        ):
            data = self.snapshot()
            change(data)
            self.assertTrue(API.alarm_in_progress(data))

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
