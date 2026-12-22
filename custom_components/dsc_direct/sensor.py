from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.const import UnitOfTime
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from . import DEVICE_INFO, Point, discover
from .api import detected_zone_count, parse_received_time


async def async_setup_entry(hass, entry, async_add_entities):
    discover(entry, async_add_entities, Reading, False)
    async_add_entities(
        [
            BridgeDiagnostic(entry.runtime_data, 'addon_version'),
            BridgeDiagnostic(entry.runtime_data, 'api_version'),
            BridgeDiagnostic(entry.runtime_data, 'event_gap_count'),
            BridgeDiagnostic(entry.runtime_data, 'bridge_restart_count'),
            BridgeDiagnostic(entry.runtime_data, 'detected_zone_count'),
            BridgeDiagnostic(entry.runtime_data, 'last_received'),
            BridgeDiagnostic(entry.runtime_data, 'freshness_threshold_seconds'),
            BridgeDiagnostic(entry.runtime_data, 'connection_uptime_seconds'),
            BridgeDiagnostic(entry.runtime_data, 'reconnect_count'),
        ]
    )


class Reading(Point, SensorEntity):
    @property
    def native_value(self):
        return self.value

    @property
    def extra_state_attributes(self):
        if self.k.endswith(('_arm', '_disarm')):
            return self.coordinator.data['actions'].get(self.k[1:].replace('_', ''), {})
        return {}


class BridgeDiagnostic(CoordinatorEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True

    def __init__(self, feed, key):
        super().__init__(feed)
        self.key = key
        self._attr_unique_id = f'dsc_direct_diagnostic_{key}'
        self._attr_translation_key = key
        self._attr_device_info = DEVICE_INFO
        if key == 'last_received':
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        elif key in ('freshness_threshold_seconds', 'connection_uptime_seconds'):
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_native_unit_of_measurement = UnitOfTime.SECONDS

    @property
    def available(self):
        return self.coordinator.data is not None

    @property
    def native_value(self):
        if self.key == 'event_gap_count':
            return self.coordinator.event_gap_count
        if self.key == 'bridge_restart_count':
            return self.coordinator.bridge_restart_count
        if self.key == 'detected_zone_count':
            return detected_zone_count(self.coordinator.data['items'])
        if self.key == 'last_received':
            return parse_received_time(self.coordinator.data.get(self.key, ''))
        return self.coordinator.data.get(self.key)
