from homeassistant.components.sensor import SensorEntity
from . import Point,discover
async def async_setup_entry(hass,entry,async_add_entities):
    discover(entry,async_add_entities,Reading,False)
class Reading(Point,SensorEntity):
    @property
    def native_value(self):return self.value
    @property
    def extra_state_attributes(self):
        if self.k.endswith(('_arm','_disarm')):
            return self.coordinator.data['actions'].get(self.k[1:].replace('_',''),{})
        return {}
