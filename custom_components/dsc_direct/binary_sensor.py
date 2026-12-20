from homeassistant.components.binary_sensor import BinarySensorEntity,BinarySensorDeviceClass
from . import Point,discover
async def async_setup_entry(hass,entry,async_add_entities):
    discover(entry,async_add_entities,Contact,True)
class Contact(Point,BinarySensorEntity):
    @property
    def is_on(self):return self.value
    @property
    def device_class(self):
        if self.k=='connection':return BinarySensorDeviceClass.CONNECTIVITY
        if self.k.endswith('_open'):return BinarySensorDeviceClass.OPENING
        if self.k.endswith('_tamper'):return BinarySensorDeviceClass.TAMPER
        return BinarySensorDeviceClass.PROBLEM
