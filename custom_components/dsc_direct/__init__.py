import asyncio
import logging
from datetime import timedelta
from pathlib import Path
import aiohttp
import voluptuous as vol
from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError, Unauthorized, UnknownUser
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed, CoordinatorEntity
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.core import callback
from .api import (
    BridgeAuthenticationError,
    BridgeError,
    BridgeProtocolError,
    DOMAIN,
    KEYPAD_PATTERN,
    alarm_in_progress,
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
CARD_VERSION = '3.1.0'
# About 30 s of failed 2 s polls; a single lost poll is not worth a Repairs entry.
FAILURES_BEFORE_ISSUE = 15
CURSORS = f'{DOMAIN}_cursors'
# Until add-on 3.1.0 these held the end of an F/A/P alarm instead of the alarm itself.
OBSOLETE_FAULTS = ('fault_620', 'fault_622', 'fault_624')


async def fetch(hass, key, cursor, host):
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
    def __init__(self, hass, entry):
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
        self.hub_id = None
        self._failures = 0
        self._issue_key = None
        self._resume_cursor()

    def _resume_cursor(self):
        """Continue after a reload where the previous feed stopped, so no event is skipped."""
        saved = self.hass.data.get(CURSORS, {}).get(self.config_entry.entry_id)
        if saved is None or saved[0] != self.host:
            return
        _, self.cursor_boot, self.cursor_seq, self.event_gap_count, self.bridge_restart_count = saved
        self.cursor = f"{self.cursor_boot}:{self.cursor_seq}"

    def save_cursor(self):
        if self.cursor:
            self.hass.data.setdefault(CURSORS, {})[self.config_entry.entry_id] = (
                self.host,
                self.cursor_boot,
                self.cursor_seq,
                self.event_gap_count,
                self.bridge_restart_count,
            )

    async def _async_update_data(self):
        try:
            data = await self._async_fetch()
        except UpdateFailed:
            self._failures += 1
            # Listeners are not called again while updates keep failing.
            if self._failures == FAILURES_BEFORE_ISSUE:
                self.update_repair_issue()
            raise
        self._failures = 0
        return data

    async def _async_fetch(self):
        try:
            data = await fetch(self.hass, self.key, self.cursor, self.host)
        except BridgeAuthenticationError as exc:
            raise ConfigEntryAuthFailed("Nieprawidłowy klucz mostka DSC Direct.") from exc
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
                    self.hass.bus.async_fire('dsc_direct_event', dict(event, session=boot))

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
        missing = count_missing_sequences(self.cursor_seq, events, latest_sequence)
        if missing:
            self.event_gap_count += missing
            self.hass.bus.async_fire(
                'dsc_direct_event_gap',
                {'reason': 'events_missing', 'count': missing, 'session': boot},
            )

    @callback
    def update_repair_issue(self):
        """Keep one actionable Repairs item for stale or unreachable bridge data."""
        if self._failures >= FAILURES_BEFORE_ISSUE:
            issue_key = 'bridge_unavailable'
        elif self._failures or not self.last_update_success:
            return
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

    @callback
    def clear_repair_issue(self):
        ir.async_delete_issue(self.hass, DOMAIN, f"bridge_status_{self.config_entry.entry_id}")


PLATFORMS = ['binary_sensor', 'sensor', 'alarm_control_panel', 'switch', 'button']

PARTITION = vol.All(vol.Coerce(int), vol.Range(min=1, max=8))
PANEL_CODE = vol.All(cv.string, vol.Match(r'^(?:[0-9]{4}|[0-9]{6})$'))
KEYPRESS_FIELDS = {
    vol.Required('partition'): PARTITION,
    vol.Required('keys'): vol.All(cv.string, vol.Match(KEYPAD_PATTERN.pattern + '$')),
}
KEYPRESS_SCHEMA = vol.Schema(KEYPRESS_FIELDS)
BYPASS_SCHEMA = vol.Schema(
    {
        vol.Required('zone'): vol.All(vol.Coerce(int), vol.Range(min=1, max=64)),
        vol.Required('bypass'): cv.boolean,
        vol.Optional('code'): PANEL_CODE,
    }
)
OUTPUT_SCHEMA = vol.Schema(
    {
        vol.Required('partition'): PARTITION,
        vol.Required('output'): vol.All(vol.Coerce(int), vol.Range(min=1, max=4)),
        vol.Optional('code'): PANEL_CODE,
    }
)


def loaded_feed(hass):
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            return entry.runtime_data
    raise HomeAssistantError('Integracja DSC Direct nie jest załadowana.')


def require_control(hass, user, partition):
    """Allow only users who may control the alarm entity of this partition."""
    entity_id = er.async_get(hass).async_get_entity_id('alarm_control_panel', DOMAIN, f'dsc_direct_alarm_p{partition}')
    if user.is_admin or (entity_id and user.permissions.check_entity(entity_id, POLICY_CONTROL)):
        return
    raise Unauthorized(user_id=user.id, entity_id=entity_id, permission=POLICY_CONTROL)


async def require_call_control(hass, call, partition):
    if call.context.user_id is None:
        return
    user = await hass.auth.async_get_user(call.context.user_id)
    if user is None:
        raise UnknownUser(context=call.context)
    require_control(hass, user, partition)


async def send_keys(hass, partition, keys):
    # One call per click keeps the order and timing of a physical keypad.
    await loaded_feed(hass).async_post('keypad', {'partition': str(partition), 'keys': keys}, refresh=False)


@websocket_api.websocket_command({vol.Required('type'): f'{DOMAIN}/keypress', **KEYPRESS_FIELDS})
@websocket_api.async_response
async def ws_keypress(hass, connection, msg):
    """Keypad card channel: unlike service calls, it does not put typed codes on the event bus."""
    require_control(hass, connection.user, msg['partition'])
    await send_keys(hass, msg['partition'], msg['keys'])
    connection.send_result(msg['id'])


async def async_setup(hass, config):
    async def keypress(call):
        await send_keys(hass, call.data['partition'], call.data['keys'])

    async def bypass_zone(call):
        feed = loaded_feed(hass)
        zone = str(call.data['zone'])
        partition = feed.data['zone_partitions'].get(zone)
        if partition not in feed.data['partitions']:
            raise HomeAssistantError(f'Linia {zone} nie jest przypisana do opisanego mieszkania.')
        await require_call_control(hass, call, partition)
        payload = {'partition': partition, 'zone': zone, 'bypass': call.data['bypass']}
        if call.data.get('code'):
            payload['pin'] = call.data['code']
        await feed.async_post('bypass', payload)

    async def command_output(call):
        await require_call_control(hass, call, call.data['partition'])
        payload = {'partition': str(call.data['partition']), 'output': str(call.data['output'])}
        if call.data.get('code'):
            payload['pin'] = call.data['code']
        await loaded_feed(hass).async_post('pgm', payload)

    websocket_api.async_register_command(hass, ws_keypress)
    async_register_admin_service(hass, DOMAIN, 'keypress', keypress, KEYPRESS_SCHEMA)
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


async def async_setup_entry(hass, entry):
    feed = Feed(hass, entry)
    await feed.async_config_entry_first_refresh()
    entry.runtime_data = feed
    feed.layout = layout_signature(feed.data)

    @callback
    def watch_layout():
        # Entities disappear for a moment during a reload, so never do it in the middle of an alarm.
        if feed.data is None or alarm_in_progress(feed.data):
            return
        if layout_signature(feed.data) != feed.layout:
            feed.layout = layout_signature(feed.data)
            _LOGGER.info('Zmieniono mieszkania lub funkcje DSC Direct; przeładowanie encji.')
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(feed.async_add_listener(watch_layout))
    entry.async_on_unload(feed.async_add_listener(feed.update_repair_issue))
    feed.update_repair_issue()
    entry.async_on_unload(feed.clear_repair_issue)
    # Apartment devices link to the hub by its registry ID, so the hub must exist first.
    hub = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, **DEVICE_INFO.as_dict())
    feed.hub_id = hub.id
    remove_obsolete_faults(hass, feed)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def remove_obsolete_faults(hass, feed):
    registry = er.async_get(hass)
    for item in OBSOLETE_FAULTS:
        entity_id = registry.async_get_entity_id('binary_sensor', DOMAIN, 'dsc_direct_' + item)
        if entity_id and item not in feed.data['items']:
            registry.async_remove(entity_id)


async def async_unload_entry(hass, entry):
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        entry.runtime_data.save_cursor()
    return unloaded


def binary(k):
    return k == 'connection' or k.startswith(('l1', 'l2', 'l3', 'l4', 'l5', 'l6', 'l7', 'l8', 'l9', 'fault_'))


def discover(entry, add, cls, want_binary):
    feed = entry.runtime_data
    known = set()

    @callback
    def scan():
        batch = []
        for k, (_, name) in feed.data['items'].items():
            if k not in known and binary(k) == want_binary:
                batch.append(cls(feed, k, name))
                known.add(k)
        if batch:
            add(batch)

    entry.async_on_unload(feed.async_add_listener(scan))
    scan()


# Shared constant: Entity metaclass turns class-level _attr_device_info into a property,
# so subclasses must not copy Point._attr_device_info.
DEVICE_INFO = DeviceInfo(
    identifiers={(DOMAIN, 'local_dsc_direct')}, name='DSC Direct', manufacturer='DSC', model='EVL4 • TPI'
)


def partition_device(feed, partition):
    """One HA device per described partition (apartment), linked to the EVL4 hub."""
    info = feed.data.get('partitions', {}).get(partition) if partition else None
    if info is None:
        return DEVICE_INFO
    return DeviceInfo(
        identifiers={(DOMAIN, f'partition_{partition}')},
        name=info['name'],
        manufacturer='DSC',
        model=f'Partycja {partition}',
        via_device_id=feed.hub_id,
    )


def zone_title(data, zone):
    """'L05 · Kuchnia' from the add-on's zone item names."""
    name = data['items'].get(f'l{zone}_open', [None, ''])[1]
    return name.rsplit(' · ', 1)[0] if ' · ' in name else f'L{int(zone):02d} · Linia {zone}'


class Point(CoordinatorEntity):
    _attr_has_entity_name = True
    _attr_device_info = DEVICE_INFO

    def __init__(self, feed, k, name):
        super().__init__(feed)
        self.k = k
        self._attr_unique_id = 'dsc_direct_' + k
        self._attr_name = name
        self._attr_device_info = partition_device(feed, item_partition(k, feed.data))

    @property
    def available(self):
        d = self.coordinator.data
        fresh = snapshot_is_fresh(d)
        return (
            super().available
            and self.k in d['items']
            and (self.k == 'connection' or (self.k == 'latest' and fresh) or fresh)
        )

    @property
    def value(self):
        return self.coordinator.data['items'].get(self.k, [None])[0]
