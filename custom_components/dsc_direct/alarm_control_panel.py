"""One opt-in DSC keypad. State is reported by the panel, not by POST success."""
import re
from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity, AlarmControlPanelEntityFeature, AlarmControlPanelState, CodeFormat,
)
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from . import Point
from .api import snapshot_is_fresh

async def async_setup_entry(hass,entry,async_add_entities):
    feed=entry.runtime_data
    known=set()
    @callback
    def scan():
        part=feed.data.get('control',{}).get('partition','')
        if isinstance(part,str) and re.fullmatch('[1-8]',part) and part not in known:
            known.add(part)
            async_add_entities([DSCPanel(feed,part)])
    entry.async_on_unload(feed.async_add_listener(scan))
    scan()

class DSCPanel(CoordinatorEntity,AlarmControlPanelEntity):
    _attr_has_entity_name=True
    _attr_device_info=Point._attr_device_info
    _attr_code_format=CodeFormat.NUMBER
    _attr_code_arm_required=True
    def __init__(self,feed,part):
        super().__init__(feed)
        self.part=part
        self._attr_unique_id='dsc_direct_alarm_p'+part
        self._attr_name='Alarm P'+part+' · tryb wybiera DSC'
    @property
    def info(self):
        info=self.coordinator.data.get('control',{})
        return info if info.get('partition')==self.part else {}
    @property
    def available(self):
        return super().available and snapshot_is_fresh(self.coordinator.data) and bool(self.info.get('fresh'))
    @property
    def alarm_state(self):
        try:return AlarmControlPanelState(self.info.get('status'))
        except (ValueError,TypeError):return None
    @property
    def supported_features(self):
        return AlarmControlPanelEntityFeature.ARM_AWAY if self.info.get('enabled') else AlarmControlPanelEntityFeature(0)
    @property
    def extra_state_attributes(self):
        return {'partition':self.part,'ready_to_arm':bool(self.available and self.info.get('token')),
                'blocked_reason':self.info.get('reason'),'last_request':self.info.get('notice'),
                'trouble':self.info.get('trouble'),'mode_selection':'DSC','remote_disarm':bool(self.info.get('disarming')),
                'ready_to_disarm':bool(self.available and self.info.get('disarm_token')),
                'disarm_blocked_reason':self.info.get('disarm_reason')}
    async def async_alarm_disarm(self,code=None):
        await self._send(code,True)
    async def async_alarm_arm_away(self,code=None):
        await self._send(code,False)
    async def _send(self,code,disarming):
        feed=self.coordinator
        info=self.info
        if disarming:
            path='disarm';token=info.get('disarm_token')
            if not self.available or not info.get('disarming') or not token or info.get('status') not in ('armed_away','armed_home','pending'):
                raise HomeAssistantError(info.get('disarm_reason') or 'Rozbrojenie niedostępne. Sprawdź aplikację DSC Direct.')
        else:
            path='arm';token=info.get('token')
            if not self.available or not info.get('enabled') or not token or info.get('status')!='disarmed':
                raise HomeAssistantError(info.get('reason') or 'Brak gotowości DSC.')
        if not isinstance(code,str) or len(code)!=info.get('digits') or not re.fullmatch(r'[0-9]{4}(?:[0-9]{2})?',code):
            raise HomeAssistantError('Wpisz kod DSC o długości zgodnej z ustawieniami aplikacji.')
        if not re.fullmatch(r'(?:[0-9a-f]{8}|local)-dsc-direct',feed.host):
            raise HomeAssistantError('Nieprawidłowy host DSC Direct.')
        try:
            async with async_get_clientsession(self.hass).post(
                f'http://{feed.host}:8100/{path}',headers={'Authorization':'Bearer '+feed.key},
                json={'partition':self.part,'token':token,'pin':code},
                allow_redirects=False,timeout=6) as response:
                status=response.status
        except Exception:
            raise HomeAssistantError('Wynik nieznany. Nie powtarzaj. Sprawdź klawiaturę DSC.') from None
        finally:
            code=None
        if status!=202:
            raise HomeAssistantError('Brak potwierdzenia wysyłki. Sprawdź stan centrali i opcje aplikacji.')
        await feed.async_request_refresh()
