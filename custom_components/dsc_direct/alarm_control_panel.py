"""One DSC alarm panel per described partition (apartment). State is reported by the panel, not by POST success."""

import re
from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
    AlarmControlPanelState,
    CodeFormat,
)
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from . import partition_device
from .api import snapshot_is_fresh

ARM_FEATURES = (
    AlarmControlPanelEntityFeature.ARM_AWAY
    | AlarmControlPanelEntityFeature.ARM_HOME
    | AlarmControlPanelEntityFeature.ARM_NIGHT
)


async def async_setup_entry(hass, entry, async_add_entities):
    feed = entry.runtime_data
    known = set()

    @callback
    def scan():
        batch = [DSCPanel(feed, p) for p in feed.data.get('partitions', {}) if p not in known]
        known.update(panel.part for panel in batch)
        if batch:
            async_add_entities(batch)

    entry.async_on_unload(feed.async_add_listener(scan))
    scan()


class DSCPanel(CoordinatorEntity, AlarmControlPanelEntity):
    _attr_has_entity_name = True
    _attr_translation_key = 'alarm'
    _attr_code_format = CodeFormat.NUMBER
    _attr_code_arm_required = True

    def __init__(self, feed, part):
        super().__init__(feed)
        self.part = part
        self._attr_unique_id = 'dsc_direct_alarm_p' + part
        self._attr_device_info = partition_device(feed, part)

    @property
    def info(self):
        return self.coordinator.data.get('partitions', {}).get(self.part, {})

    @property
    def features(self):
        return self.coordinator.data.get('features', {})

    @property
    def available(self):
        return super().available and snapshot_is_fresh(self.coordinator.data) and bool(self.info.get('fresh'))

    @property
    def alarm_state(self):
        try:
            return AlarmControlPanelState(self.info.get('status'))
        except (ValueError, TypeError):
            return None

    @property
    def supported_features(self):
        return ARM_FEATURES if self.features.get('arming') else AlarmControlPanelEntityFeature(0)

    @property
    def extra_state_attributes(self):
        info = self.info
        attributes = {
            'partition': self.part,
            'state_text': info.get('state'),
            'ready_to_arm': bool(self.available and info.get('arm_token')),
            'blocked_reason': info.get('arm_reason'),
            'ready_to_disarm': bool(self.available and info.get('disarm_token')),
            'disarm_blocked_reason': info.get('disarm_reason'),
            'last_request': info.get('notice'),
            'trouble': info.get('trouble'),
            'chime': info.get('chime'),
            'keypad': bool(self.features.get('keypad')),
        }
        if self.part == '1' and self.coordinator.data.get('keypad_leds'):
            attributes['keypad_leds'] = self.coordinator.data['keypad_leds']
        return attributes

    async def async_alarm_disarm(self, code=None):
        await self._send(code, 'disarm')

    async def async_alarm_arm_away(self, code=None):
        await self._send(code, 'away')

    async def async_alarm_arm_home(self, code=None):
        await self._send(code, 'home')

    async def async_alarm_arm_night(self, code=None):
        await self._send(code, 'night')

    async def _send(self, code, mode):
        feed = self.coordinator
        info = self.info
        if mode == 'disarm':
            token = info.get('disarm_token')
            if not self.available or not self.features.get('disarming') or not token:
                raise HomeAssistantError(
                    info.get('disarm_reason') or 'Rozbrojenie niedostępne. Sprawdź aplikację DSC Direct.'
                )
        else:
            token = info.get('arm_token')
            if not self.available or not self.features.get('arming') or not token or info.get('status') != 'disarmed':
                raise HomeAssistantError(info.get('arm_reason') or 'Brak gotowości DSC.')
        digits = feed.data.get('digits')
        if not isinstance(code, str) or len(code) != digits or not re.fullmatch(r'[0-9]{4}(?:[0-9]{2})?', code):
            raise HomeAssistantError('Wpisz kod DSC o długości zgodnej z ustawieniami aplikacji.')
        payload = {'partition': self.part, 'token': token, 'pin': code}
        if mode != 'disarm':
            payload['mode'] = mode
        code = None
        await feed.async_post('disarm' if mode == 'disarm' else 'arm', payload)
