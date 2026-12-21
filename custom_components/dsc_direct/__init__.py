import asyncio
import logging
from datetime import timedelta
import aiohttp
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator,UpdateFailed,CoordinatorEntity
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.core import callback
from .api import (
    BridgeAuthenticationError,
    BridgeError,
    BridgeProtocolError,
    DOMAIN,
    count_missing_sequences,
    normalize_host,
    snapshot_is_fresh,
    validate_key,
    validate_snapshot,
)

async def fetch(hass,key,cursor,host):
    host = normalize_host(host)
    key = validate_key(key)
    headers = {'Authorization': 'Bearer ' + key, 'X-Cursor': cursor}
    try:
        async with async_get_clientsession(hass).get(
            f'http://{host}:8100/snapshot',
            headers=headers,
            timeout=5,
            allow_redirects=False,
        ) as response:
            if response.status in (401, 403):
                raise BridgeAuthenticationError("bridge_authentication_failed")
            if response.status != 200:
                raise BridgeError("bridge_http_error")
            try:
                data = await response.json()
            except (aiohttp.ClientError, ValueError) as exc:
                raise BridgeProtocolError("invalid_json") from exc
    except asyncio.TimeoutError as exc:
        raise BridgeError("bridge_timeout") from exc
    except aiohttp.ClientError as exc:
        raise BridgeError("bridge_connection_failed") from exc
    return validate_snapshot(data)

class Feed(DataUpdateCoordinator):
    def __init__(self,hass,entry):
        super().__init__(
            hass,
            logging.getLogger(__name__),
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(seconds=2),
        )
        self.host = normalize_host(entry.data.get('host', 'local-dsc-direct'))
        self.key = validate_key(entry.data['bridge_key'])
        self.cursor = ''
        self.cursor_boot = None
        self.cursor_seq = 0
        self.event_gap_count = 0
        self.bridge_restart_count = 0
        self._issue_key = None

    async def _async_update_data(self):
        try:
            data = await fetch(self.hass, self.key, self.cursor, self.host)
        except BridgeAuthenticationError as exc:
            raise UpdateFailed("Nieprawidłowy klucz mostka DSC Direct.") from exc
        except (BridgeError, ValueError, TypeError) as exc:
            raise UpdateFailed("Brak połączenia lub niezgodna odpowiedź DSC Direct.") from exc

        boot = data['boot']
        sequence = data['seq']
        had_cursor = bool(self.cursor)
        if self.cursor_boot == boot:
            if sequence < self.cursor_seq:
                raise UpdateFailed("Numer zdarzenia mostka cofnął się.")
            self._detect_event_gaps(data['events'], sequence, boot)
        elif self.cursor_boot is not None:
            self.bridge_restart_count += 1
            self.hass.bus.async_fire(
                'dsc_direct_event_gap',
                {'reason': 'bridge_restarted', 'session': boot},
            )

        if had_cursor:
            for event in data['events']:
                if self.cursor_boot != boot or event['seq'] > self.cursor_seq:
                    self.hass.bus.async_fire(
                        'dsc_direct_event', dict(event, session=boot)
                    )

        self.cursor_boot = boot
        self.cursor_seq = sequence
        self.cursor = f"{boot}:{sequence}"
        return data

    def _detect_event_gaps(self, events, latest_sequence, boot):
        """Report sequences lost while the bridge's bounded event queue rolled over."""
        missing = count_missing_sequences(
            self.cursor_seq, events, latest_sequence
        )
        if missing:
            self.event_gap_count += missing
            self.hass.bus.async_fire(
                'dsc_direct_event_gap',
                {'reason': 'events_missing', 'count': missing, 'session': boot},
            )

    @callback
    def update_repair_issue(self):
        """Keep one actionable Repairs item for stale or unreachable bridge data."""
        if not self.last_update_success:
            issue_key = 'bridge_unavailable'
        elif not snapshot_is_fresh(self.data):
            issue_key = 'stale_panel_data'
        else:
            issue_key = None

        if issue_key == self._issue_key:
            return
        issue_id = f"bridge_status_{self.config_entry.entry_id}"
        if self._issue_key is not None:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        if issue_key is not None:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                config_entry_id=self.config_entry.entry_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=issue_key,
            )
        self._issue_key = issue_key


PLATFORMS = ['binary_sensor', 'sensor', 'alarm_control_panel']

async def async_setup_entry(hass,entry):
    feed=Feed(hass,entry)
    await feed.async_config_entry_first_refresh()
    entry.runtime_data=feed
    entry.async_on_unload(feed.async_add_listener(feed.update_repair_issue))
    feed.update_repair_issue()
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    await hass.config_entries.async_forward_entry_setups(entry,PLATFORMS)
    return True

async def async_unload_entry(hass,entry):
    return await hass.config_entries.async_unload_platforms(entry,PLATFORMS)

async def async_reload_entry(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)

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

# Shared constant: Entity metaclass turns class-level _attr_device_info into a property,
# so subclasses must not copy Point._attr_device_info.
DEVICE_INFO=DeviceInfo(identifiers={(DOMAIN,'local_dsc_direct')},name='DSC Direct',manufacturer='DSC',model='EVL4 • TPI')

class Point(CoordinatorEntity):
    _attr_has_entity_name=True
    _attr_device_info=DEVICE_INFO
    def __init__(self,feed,k,name):
        super().__init__(feed);self.k=k;self._attr_unique_id='dsc_direct_'+k;self._attr_name=name
    @property
    def available(self):
        d=self.coordinator.data
        fresh = snapshot_is_fresh(d)
        return super().available and self.k in d['items'] and (
            self.k == 'connection' or (self.k == 'latest' and fresh) or fresh
        )
    @property
    def value(self):return self.coordinator.data['items'].get(self.k,[None])[0]
