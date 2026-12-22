from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from . import DEVICE_INFO, Point, discover
from .api import snapshot_is_fresh


async def async_setup_entry(hass, entry, async_add_entities):
    discover(entry, async_add_entities, Contact, True)
    async_add_entities(
        [
            BridgeDiagnostic(entry.runtime_data, 'data_stale'),
            BridgeDiagnostic(entry.runtime_data, 'storage_problem'),
            BridgeDiagnostic(entry.runtime_data, 'event_history_gap'),
        ]
    )


class Contact(Point, BinarySensorEntity):
    @property
    def is_on(self):
        return self.value

    @property
    def device_class(self):
        if self.k == 'connection':
            return BinarySensorDeviceClass.CONNECTIVITY
        zone = self.k.partition('_')[0]
        zone = zone[1:] if zone.startswith('l') else ''
        zone_type = self.coordinator.data.get('zone_types', {}).get(zone)
        if self.k.endswith('_alarm'):
            return {
                'motion': BinarySensorDeviceClass.MOTION,
                'smoke': BinarySensorDeviceClass.SMOKE,
                'glass_break': BinarySensorDeviceClass.SOUND,
                'water': BinarySensorDeviceClass.MOISTURE,
            }.get(zone_type, BinarySensorDeviceClass.PROBLEM)
        if self.k.endswith('_open'):
            return BinarySensorDeviceClass.OPENING
        if self.k.endswith('_tamper'):
            return BinarySensorDeviceClass.TAMPER
        return BinarySensorDeviceClass.PROBLEM


class BridgeDiagnostic(CoordinatorEntity, BinarySensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_has_entity_name = True

    def __init__(self, feed, key):
        super().__init__(feed)
        self.key = key
        self._attr_unique_id = f'dsc_direct_diagnostic_{key}'
        self._attr_translation_key = key
        self._attr_device_info = DEVICE_INFO

    @property
    def available(self):
        return self.coordinator.data is not None

    @property
    def is_on(self):
        data = self.coordinator.data
        if self.key == 'data_stale':
            return not self.coordinator.last_update_success or not snapshot_is_fresh(data)
        if self.key == 'event_history_gap':
            return bool(data.get('events_gap'))
        return bool(data.get('storage_problem'))
