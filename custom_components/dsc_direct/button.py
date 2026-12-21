"""PGM (command output) buttons, one per described output in each apartment."""
from homeassistant.components.button import ButtonEntity
from homeassistant.core import callback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from . import partition_device
from .api import snapshot_is_fresh


async def async_setup_entry(hass, entry, async_add_entities):
    feed = entry.runtime_data
    known = set()

    @callback
    def scan():
        data = feed.data
        if not data['features'].get('pgm'):
            return
        batch = []
        for partition in data['partitions']:
            for output in data['pgm_outputs']:
                if (partition, output) not in known:
                    known.add((partition, output))
                    batch.append(OutputButton(feed, partition, output))
        if batch:
            async_add_entities(batch)

    entry.async_on_unload(feed.async_add_listener(scan))
    scan()


class OutputButton(CoordinatorEntity, ButtonEntity):
    _attr_has_entity_name = True
    _attr_icon = 'mdi:gate'

    def __init__(self, feed, partition, output):
        super().__init__(feed)
        self.partition = partition
        self.output = output
        self._attr_unique_id = f'dsc_direct_pgm_p{partition}_o{output}'
        self._attr_name = feed.data['pgm_outputs'][output]
        self._attr_device_info = partition_device(feed.data, partition)

    @property
    def available(self):
        data = self.coordinator.data
        return (
            super().available
            and data.get('live') is True
            and snapshot_is_fresh(data)
            and bool(data['features'].get('pgm'))
            and self.output in data['pgm_outputs']
        )

    @property
    def extra_state_attributes(self):
        return {'partition': self.partition, 'output': int(self.output)}

    async def async_press(self):
        await self.coordinator.async_post('pgm', {'partition': self.partition, 'output': self.output})
