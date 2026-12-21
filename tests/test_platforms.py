import importlib
import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]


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

    def assert_device_info(self, entity):
        info = entity.device_info
        self.assertIsInstance(info, dict)
        self.assertEqual(info["identifiers"], {("dsc_direct", "local_dsc_direct")})

    def test_every_entity_shares_the_device(self):
        feed = SimpleNamespace()
        alarm = self.platform("alarm_control_panel")
        sensor = self.platform("sensor")
        binary_sensor = self.platform("binary_sensor")

        for entity in (
            alarm.DSCPanel(feed, "1"),
            sensor.Reading(feed, "latest", "Ostatnie zdarzenie"),
            sensor.BridgeDiagnostic(feed, "api_version"),
            binary_sensor.Contact(feed, "connection", "Połączenie EVL4"),
            binary_sensor.BridgeDiagnostic(feed, "data_stale"),
        ):
            with self.subTest(entity=type(entity).__module__ + "." + type(entity).__name__):
                self.assert_device_info(entity)


if __name__ == "__main__":
    unittest.main()
