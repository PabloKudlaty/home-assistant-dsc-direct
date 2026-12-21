import asyncio
import logging
from datetime import timedelta
from pathlib import Path
import aiohttp
import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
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
    KEYPAD_PATTERN,
    count_missing_sequences,
    item_partition,
    layout_signature,
    normalize_host,
    snapshot_is_fresh,
    validate_key,
    validate_snapshot,
)

_LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
CARD_URL = '/dsc_direct/dsc-keypad-card.js'
CARD_VERSION = '3.0.0'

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

    async def async_post(self, path, payload, refresh=True):
        """Send one command to the add-on; the result is reported later by the panel itself."""
        try:
            async with async_get_clientsession(self.hass).post(
                f'http://{self.host}:8100/{path}',
                headers={'Authorization': 'Bearer ' + self.key},
                json=payload,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=6),
            ) as response:
                status = response.status
                try:
                    message = (await response.json(content_type=None)).get('message', '')
                except (aiohttp.ClientError, ValueError, AttributeError):
                    message = ''
        except (aiohttp.ClientError, asyncio.TimeoutError):
            raise HomeAssistantError('Wynik nieznany. Nie powtarzaj. Sprawdź klawiaturę DSC.') from None
        finally:
            payload = None
        if status == 403 and not message:
            message = 'Funkcja wyłączona w opcjach aplikacji DSC Direct.'
        if status not in (200, 202):
            raise HomeAssistantError(message or 'Brak potwierdzenia wysyłki. Sprawdź stan centrali.')
        if refresh:
            await self.async_request_refresh()
        return message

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


PLATFORMS = ['binary_sensor', 'sensor', 'alarm_control_panel', 'switch', 'button']

PARTITION = vol.All(vol.Coerce(int), vol.Range(min=1, max=8))
KEYPRESS_SCHEMA = vol.Schema({
    vol.Required('partition'): PARTITION,
    vol.Required('keys'): vol.All(cv.string, vol.Match(KEYPAD_PATTERN.pattern + '$')),
})
BYPASS_SCHEMA = vol.Schema({
    vol.Required('zone'): vol.All(vol.Coerce(int), vol.Range(min=1, max=64)),
    vol.Required('bypass'): cv.boolean,
})
OUTPUT_SCHEMA = vol.Schema({
    vol.Required('partition'): PARTITION,
    vol.Required('output'): vol.All(vol.Coerce(int), vol.Range(min=1, max=4)),
    vol.Optional('code'): vol.All(cv.string, vol.Match(r'^(?:[0-9]{4}|[0-9]{6})$')),
})


def loaded_feed(hass):
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            return entry.runtime_data
    raise HomeAssistantError('Integracja DSC Direct nie jest załadowana.')


async def async_setup(hass, config):
    async def keypress(call):
        # One call per click keeps the order and timing of a physical keypad.
        await loaded_feed(hass).async_post(
            'keypad', {'partition': str(call.data['partition']), 'keys': call.data['keys']}, refresh=False
        )

    async def bypass_zone(call):
        feed = loaded_feed(hass)
        zone = str(call.data['zone'])
        partition = feed.data['zone_partitions'].get(zone)
        if partition not in feed.data['partitions']:
            raise HomeAssistantError(f'Linia {zone} nie jest przypisana do opisanego mieszkania.')
        await feed.async_post('bypass', {'partition': partition, 'zone': zone, 'bypass': call.data['bypass']})

    async def command_output(call):
        payload = {'partition': str(call.data['partition']), 'output': str(call.data['output'])}
        if call.data.get('code'):
            payload['pin'] = call.data['code']
        await loaded_feed(hass).async_post('pgm', payload)

    hass.services.async_register(DOMAIN, 'keypress', keypress, KEYPRESS_SCHEMA)
    hass.services.async_register(DOMAIN, 'bypass_zone', bypass_zone, BYPASS_SCHEMA)
    hass.services.async_register(DOMAIN, 'command_output', command_output, OUTPUT_SCHEMA)
    await register_card(hass)
    return True


async def register_card(hass):
    """Serve the keypad card; skipped when HTTP or the frontend is not running."""
    if hass.http is None or 'frontend' not in hass.config.components:
        return
    from homeassistant.components.frontend import add_extra_js_url
    from homeassistant.components.http import StaticPathConfig

    path = Path(__file__).parent / 'frontend' / 'dsc-keypad-card.js'
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(path), False)])
    add_extra_js_url(hass, f'{CARD_URL}?v={CARD_VERSION}')


async def async_setup_entry(hass,entry):
    feed=Feed(hass,entry)
    await feed.async_config_entry_first_refresh()
    entry.runtime_data=feed
    feed.layout = layout_signature(feed.data)

    @callback
    def watch_layout():
        if feed.data is not None and layout_signature(feed.data) != feed.layout:
            feed.layout = layout_signature(feed.data)
            _LOGGER.info('Zmieniono mieszkania lub funkcje DSC Direct; przeładowanie encji.')
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(feed.async_add_listener(watch_layout))
    entry.async_on_unload(feed.async_add_listener(feed.update_repair_issue))
    feed.update_repair_issue()
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    # Apartment devices link to the hub via via_device, so the hub must exist first.
    dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, **DEVICE_INFO)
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


def partition_device(data, partition):
    """One HA device per described partition (apartment), linked to the EVL4 hub."""
    info = data.get('partitions', {}).get(partition) if partition else None
    if info is None:
        return DEVICE_INFO
    return DeviceInfo(
        identifiers={(DOMAIN, f'partition_{partition}')},
        name=info['name'],
        manufacturer='DSC',
        model=f'Partycja {partition}',
        via_device=(DOMAIN, 'local_dsc_direct'),
    )


def zone_title(data, zone):
    """'L05 · Kuchnia' from the add-on's zone item names."""
    name = data['items'].get(f'l{zone}_open', [None, ''])[1]
    return name.rsplit(' · ', 1)[0] if ' · ' in name else f'L{int(zone):02d} · Linia {zone}'


class Point(CoordinatorEntity):
    _attr_has_entity_name=True
    _attr_device_info=DEVICE_INFO
    def __init__(self,feed,k,name):
        super().__init__(feed);self.k=k;self._attr_unique_id='dsc_direct_'+k;self._attr_name=name
        self._attr_device_info=partition_device(feed.data,item_partition(k,feed.data))
    @property
    def available(self):
        d=self.coordinator.data
        fresh = snapshot_is_fresh(d)
        return super().available and self.k in d['items'] and (
            self.k == 'connection' or (self.k == 'latest' and fresh) or fresh
        )
    @property
    def value(self):return self.coordinator.data['items'].get(self.k,[None])[0]