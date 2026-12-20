import re
from datetime import timedelta
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator,UpdateFailed,CoordinatorEntity
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.core import callback
import logging
DOMAIN='dsc_direct'
PLATFORMS=['binary_sensor','sensor','alarm_control_panel']
LOG=logging.getLogger(__name__)

async def fetch(hass,key,cursor,host):
    if not re.fullmatch(r'(?:[0-9a-f]{8}|local)-dsc-direct',host):raise ValueError('host')
    headers={'Authorization':'Bearer '+key,'X-Cursor':cursor}
    async with async_get_clientsession(hass).get(f'http://{host}:8100/snapshot',headers=headers,timeout=5,allow_redirects=False) as response:
        if response.status!=200:raise ValueError('bridge')
        data=await response.json()
        if not isinstance(data.get('items'),dict) or 'connection' not in data['items']:raise ValueError('snapshot')
        return data

class Feed(DataUpdateCoordinator):
    def __init__(self,hass,entry):
        super().__init__(hass,LOG,name=DOMAIN,config_entry=entry,update_interval=timedelta(seconds=2))
        self.host=entry.data.get('host','local-dsc-direct');self.key=entry.data['bridge_key'];self.cursor=''
    async def _async_update_data(self):
        try:data=await fetch(self.hass,self.key,self.cursor,self.host)
        except Exception as exc:raise UpdateFailed('Brak połączenia z DSC Direct') from exc
        if self.cursor:
            for event in data['events']:
                self.hass.bus.async_fire('dsc_direct_event',dict(event,session=data['boot']))
        self.cursor=f"{data['boot']}:{data['seq']}"
        return data

async def async_setup_entry(hass,entry):
    feed=Feed(hass,entry)
    await feed.async_config_entry_first_refresh()
    entry.runtime_data=feed
    await hass.config_entries.async_forward_entry_setups(entry,PLATFORMS)
    return True

async def async_unload_entry(hass,entry):
    return await hass.config_entries.async_unload_platforms(entry,PLATFORMS)

def binary(k):return k=='connection' or k.startswith(('l1','l2','l3','l4','l5','l6','l7','l8','l9','fault_'))

def discover(entry,add,cls,want_binary):
    feed=entry.runtime_data;known=set()
    @callback
    def scan():
        batch=[]
        for k,(_,name) in feed.data['items'].items():
            if k not in known and binary(k)==want_binary:
                batch.append(cls(feed,k,name));known.add(k)
        if batch:add(batch)
    entry.async_on_unload(feed.async_add_listener(scan));scan()

class Point(CoordinatorEntity):
    _attr_has_entity_name=True
    _attr_device_info=DeviceInfo(identifiers={(DOMAIN,'local_dsc_direct')},name='DSC Direct',manufacturer='DSC',model='EVL4 • TPI')
    def __init__(self,feed,k,name):
        super().__init__(feed);self.k=k;self._attr_unique_id='dsc_direct_'+k;self._attr_name=name
    @property
    def available(self):
        d=self.coordinator.data
        return super().available and self.k in d['items'] and (self.k in ('connection','latest') or d['live'])
    @property
    def value(self):return self.coordinator.data['items'].get(self.k,[None])[0]
