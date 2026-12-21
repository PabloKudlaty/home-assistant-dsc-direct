import importlib
import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA = {
    "partitions": {
        "1": {"name": "Mieszkanie 1", "fresh": True, "status": "disarmed", "chime": None},
        "2": {"name": "Mieszkanie 2", "fresh": True, "status": "armed_away", "chime": True},
    },
    "features": {"arming": True, "disarming": True, "keypad": True, "bypass": True, "chime": True, "pgm": True},
    "digits": 4,
    "zone_partitions": {"5": "2"},
    "bypassed": ["5"],
    "pgm_outputs": {"1": "Brama"},
    "keypad_leds": {},
    "items": {"connection": [True, "Połączenie EVL4"], "l5_open": [False, "L05 · Kuchnia · Naruszenie"]},
}


@unittest.skipIf(
    importlib.util.find_spec("homeassistant") is None,
    "homeassistant is not installed",
)
class PlatformImportTests(unittest.TestCase):
    """Home Assistant's Entity metaclass rejects some class definitions at import time."""

    @classmethod
    def setUpClass(cls):
        if str(REPO_ROOT) not in sys.path:
            sys.path.insert(0, str(REPO_ROOT))

    def platform(self, name):
        return importlib.import_module(f"custom_components.dsc_direct.{name}")

    def identifiers(self, entity):
        info = entity.device_info
        self.assertIsInstance(info, dict)
        return info["identifiers"]

    def test_entities_are_grouped_per_apartment(self):
        feed = SimpleNamespace(data=DATA)
        hub = {("dsc_direct", "local_dsc_direct")}
        apartment_1 = {("dsc_direct", "partition_1")}
        apartment_2 = {("dsc_direct", "partition_2")}
        alarm = self.platform("alarm_control_panel")
        sensor = self.platform("sensor")
        binary_sensor = self.platform("binary_sensor")
        switch = self.platform("switch")
        button = self.platform("button")

        expected = [
            (alarm.DSCPanel(feed, "1"), apartment_1),
            (sensor.Reading(feed, "p2", "Stan"), apartment_2),
            (sensor.Reading(feed, "latest", "Ostatnie zdarzenie"), hub),
            (sensor.BridgeDiagnostic(feed, "api_version"), hub),
            (binary_sensor.Contact(feed, "l5_open", "L05 · Kuchnia · Naruszenie"), apartment_2),
            (binary_sensor.Contact(feed, "connection", "Połączenie EVL4"), hub),
            (binary_sensor.BridgeDiagnostic(feed, "data_stale"), hub),
            (switch.BypassSwitch(feed, "5", "2"), apartment_2),
            (switch.ChimeSwitch(feed, "1"), apartment_1),
            (button.OutputButton(feed, "1", "1"), apartment_1),
        ]
        for entity, identifiers in expected:
            with self.subTest(entity=type(entity).__module__ + "." + type(entity).__name__):
                self.assertEqual(self.identifiers(entity), identifiers)

        apartment = alarm.DSCPanel(feed, "2").device_info
        self.assertEqual(apartment["name"], "Mieszkanie 2")
        self.assertEqual(apartment["via_device"], ("dsc_direct", "local_dsc_direct"))
        self.assertEqual(switch.BypassSwitch(feed, "5", "2").name, "L05 · Kuchnia · Bypass")


if __name__ == "__main__":
    unittest.main()
