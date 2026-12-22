"""Zone bypass and chime switches. Their state always comes from panel reports."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from . import partition_device, zone_title
from .api import snapshot_is_fresh


async def async_setup_entry(hass, entry, async_add_entities):
    feed = entry.runtime_data
    known = set()

    @callback
    def scan():
        data = feed.data
        batch = []
        if data['features'].get('bypass'):
            for zone, partition in data['zone_partitions'].items():
                if partition in data['partitions'] and ('bypass', zone) not in known:
                    known.add(('bypass', zone))
                    batch.append(BypassSwitch(feed, zone, partition))
        if data['features'].get('chime'):
            for partition in data['partitions']:
                if ('chime', partition) not in known:
                    known.add(('chime', partition))
                    batch.append(ChimeSwitch(feed, partition))
        if batch:
            async_add_entities(batch)

    entry.async_on_unload(feed.async_add_listener(scan))
    scan()


class PanelSwitch(CoordinatorEntity, SwitchEntity):
    _attr_has_entity_name = True
    feature = ''

    def __init__(self, feed, partition):
        super().__init__(feed)
        self.partition = partition
        self._attr_device_info = partition_device(feed, partition)

    @property
    def available(self):
        data = self.coordinator.data
        return (
            super().available
            and snapshot_is_fresh(data)
            and bool(data['features'].get(self.feature))
            and self.partition in data['partitions']
        )


class BypassSwitch(PanelSwitch):
    _attr_icon = 'mdi:shield-off-outline'
    feature = 'bypass'

    def __init__(self, feed, zone, partition):
        super().__init__(feed, partition)
        self.zone = zone
        self._attr_unique_id = f'dsc_direct_bypass_l{zone}'
        self._attr_name = zone_title(feed.data, zone) + ' · Bypass'

    @property
    def is_on(self):
        bypassed = self.coordinator.data.get('bypassed')
        return None if bypassed is None else self.zone in bypassed

    @property
    def extra_state_attributes(self):
        return {'zone': int(self.zone), 'partition': self.partition}

    async def async_turn_on(self, **kwargs):
        await self._set(True)

    async def async_turn_off(self, **kwargs):
        await self._set(False)

    async def _set(self, bypass):
        if self.coordinator.data.get('bypass_code'):
            # Home Assistant switches cannot ask for a code.
            raise HomeAssistantError(
                'Centrala wymaga kodu do bypassu. Użyj panelu aplikacji DSC Direct albo karty klawiatury: '
                f'*1, kod, {int(self.zone):02d}, #.'
            )
        await self.coordinator.async_post('bypass', {'partition': self.partition, 'zone': self.zone, 'bypass': bypass})


class ChimeSwitch(PanelSwitch):
    _attr_translation_key = 'chime'
    feature = 'chime'

    def __init__(self, feed, partition):
        super().__init__(feed, partition)
        self._attr_unique_id = f'dsc_direct_chime_p{partition}'

    @property
    def is_on(self):
        return self.coordinator.data['partitions'].get(self.partition, {}).get('chime')

    @property
    def assumed_state(self):
        return self.is_on is None

    async def async_turn_on(self, **kwargs):
        await self.coordinator.async_post('chime', {'partition': self.partition, 'enabled': True})

    async def async_turn_off(self, **kwargs):
        await self.coordinator.async_post('chime', {'partition': self.partition, 'enabled': False})
