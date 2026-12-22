"""Behaviour that needs a running Home Assistant core; the add-on bridge is replaced by an in-memory snapshot."""

import asyncio
import copy
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
KEY = 'k' * 32
SNAPSHOT = {
    'api_version': 2,
    'addon_version': '3.1.0',
    'boot': '0123456789abcdef0123',
    'seq': 1,
    'live': True,
    'data_fresh': True,
    'partitions': {'1': {'name': 'Mieszkanie 1', 'fresh': True, 'status': 'disarmed'}},
    'features': {'keypad': True, 'bypass': True},
    'digits': 4,
    'zone_partitions': {'5': '1'},
    'bypassed': [],
    'pgm_outputs': {},
    'keypad_leds': {},
    'actions': {},
    'items': {'connection': [True, 'Połączenie EVL4'], 'l5_open': [False, 'L05 · Linia 5 · Naruszenie']},
    'events': [],
}


@unittest.skipIf(importlib.util.find_spec('homeassistant') is None, 'homeassistant is not installed')
class HomeAssistantTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if str(REPO_ROOT) not in sys.path:
            sys.path.insert(0, str(REPO_ROOT))
        from homeassistant import bootstrap, config_entries, loader
        from homeassistant.auth import auth_manager_from_config
        from homeassistant.core import HomeAssistant
        from homeassistant.setup import async_setup_component

        import custom_components
        import custom_components.dsc_direct as dsc
        from custom_components.dsc_direct import config_flow

        self.dsc = dsc
        self.snapshot = copy.deepcopy(SNAPSHOT)
        self.error = None
        self.posts = []
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.hass = hass = HomeAssistant(folder.name)
        self.addAsyncCleanup(hass.async_stop, force=True)
        loader.async_setup(hass)
        hass.config_entries = config_entries.ConfigEntries(hass, {})
        await bootstrap.async_load_base_functionality(hass)
        hass.auth = await auth_manager_from_config(hass, [], [])
        integration = loader.Integration.resolve_from_root(hass, custom_components, 'dsc_direct')
        hass.data[loader.DATA_CUSTOM_COMPONENTS] = {'dsc_direct': integration}
        self.assertTrue(await async_setup_component(hass, 'websocket_api', {}))

        async def fetch(hass, key, cursor, host):
            if key != KEY:
                raise dsc.BridgeAuthenticationError('bridge_authentication_failed')
            if self.error:
                raise self.error
            data = copy.deepcopy(self.snapshot)
            after = int(cursor.rpartition(':')[2]) if cursor else 0
            data['events'] = [event for event in data['events'] if event['seq'] > after]
            return dsc.validate_snapshot(data)

        async def post(feed, path, payload, refresh=True):
            self.posts.append((path, payload))

        for target, name, new in (
            (dsc, 'fetch', fetch),
            (config_flow, 'fetch', fetch),
            (dsc.Feed, 'async_post', post),
        ):
            patcher = patch.object(target, name, new)
            patcher.start()
            self.addCleanup(patcher.stop)

        flow = await hass.config_entries.flow.async_init('dsc_direct', context={'source': 'user'})
        await hass.config_entries.flow.async_configure(flow['flow_id'], {'host': 'local-dsc-direct', 'bridge_key': KEY})
        await hass.async_block_till_done()
        self.entry = hass.config_entries.async_entries('dsc_direct')[0]

    async def refresh(self):
        await self.entry.runtime_data.async_refresh()
        await self.hass.async_block_till_done()

    async def keypress(self, user):
        done = self.hass.loop.create_future()
        connection = SimpleNamespace(
            user=user,
            send_result=lambda msg_id, *_: done.set_result('ok'),
            async_handle_exception=lambda msg, err: done.set_result(type(err).__name__),
        )
        self.dsc.ws_keypress(
            self.hass, connection, {'id': 1, 'type': 'dsc_direct/keypress', 'partition': 1, 'keys': '7'}
        )
        return await asyncio.wait_for(done, 5)

    async def test_keypad_permissions_and_private_channel(self):
        from homeassistant.core import Context
        from homeassistant.exceptions import Unauthorized

        service_calls = []
        self.hass.bus.async_listen('call_service', service_calls.append)
        admin, user, viewer = [
            await self.hass.auth.async_create_user(group, group_ids=[group])
            for group in ('system-admin', 'system-users', 'system-read-only')
        ]
        self.assertEqual([await self.keypress(u) for u in (admin, user, viewer)], ['ok', 'ok', 'Unauthorized'])
        self.assertEqual(self.posts, [('keypad', {'partition': '1', 'keys': '7'})] * 2)
        self.assertEqual(service_calls, [])

        async def call(service, data, caller):
            await self.hass.services.async_call(
                'dsc_direct', service, data, blocking=True, context=Context(user_id=caller.id)
            )

        await call('keypress', {'partition': 1, 'keys': '7'}, admin)
        await call('bypass_zone', {'zone': 5, 'bypass': True}, user)
        for service, data, caller in (
            ('keypress', {'partition': 1, 'keys': '7'}, user),
            ('bypass_zone', {'zone': 5, 'bypass': True}, viewer),
            ('command_output', {'partition': 1, 'output': 1}, viewer),
        ):
            with self.subTest(service=service), self.assertRaises(Unauthorized):
                await call(service, data, caller)
        self.assertEqual(len(self.posts), 4)

    async def test_reload_waits_for_end_of_alarm_and_keeps_events(self):
        events = []
        self.hass.bus.async_listen('dsc_direct_event', lambda event: events.append(event.data['seq']))
        feed = self.entry.runtime_data
        self.snapshot['partitions']['1']['status'] = 'triggered'
        self.snapshot['zone_partitions']['9'] = '1'
        self.snapshot.update(seq=2, events=[{'seq': 2, 'message': 'Alarm'}])
        await self.refresh()
        self.assertIs(self.entry.runtime_data, feed)

        def event_between_feeds():
            self.snapshot.update(seq=3, events=[*self.snapshot['events'], {'seq': 3, 'message': 'Rozbrojenie'}])

        self.entry.async_on_unload(event_between_feeds)
        self.snapshot['partitions']['1']['status'] = 'disarmed'
        await self.refresh()
        self.assertIsNot(self.entry.runtime_data, feed)
        self.assertEqual(events, [2, 3])
        self.assertEqual(self.entry.runtime_data.event_gap_count, 0)

    async def test_bypass_code_is_passed_only_by_service(self):
        from homeassistant.exceptions import HomeAssistantError
        from homeassistant.helpers import entity_registry as er

        self.snapshot['bypass_code'] = True
        await self.refresh()
        switch = er.async_get(self.hass).async_get_entity_id('switch', 'dsc_direct', 'dsc_direct_bypass_l5')
        with self.assertRaisesRegex(HomeAssistantError, 'wymaga kodu'):
            await self.hass.services.async_call('switch', 'turn_on', {'entity_id': switch}, blocking=True)
        self.assertEqual(self.posts, [])
        await self.hass.services.async_call(
            'dsc_direct', 'bypass_zone', {'zone': 5, 'bypass': True, 'code': '1234'}, blocking=True
        )
        self.assertEqual(self.posts, [('bypass', {'partition': '1', 'zone': '5', 'bypass': True, 'pin': '1234'})])

    async def test_repair_issue_ignores_short_outage(self):
        from homeassistant.helpers import issue_registry as ir

        def issues():
            return [
                issue.translation_key for key, issue in ir.async_get(self.hass).issues.items() if key[0] == 'dsc_direct'
            ]

        self.error = self.dsc.BridgeError('bridge_timeout')
        for _ in range(self.dsc.FAILURES_BEFORE_ISSUE - 1):
            await self.refresh()
        self.assertEqual(issues(), [])
        await self.refresh()
        self.assertEqual(issues(), ['bridge_unavailable'])
        self.error = None
        self.snapshot['data_fresh'] = False
        await self.refresh()
        self.assertEqual(issues(), ['stale_panel_data'])
        await self.hass.config_entries.async_unload(self.entry.entry_id)
        self.assertEqual(issues(), [])

    async def test_rejected_key_starts_reauth(self):
        self.entry.runtime_data.key = 'x' * 32
        await self.refresh()
        flow = self.hass.config_entries.flow.async_progress()[0]
        self.assertEqual(flow['step_id'], 'reauth_confirm')
        configure = self.hass.config_entries.flow.async_configure
        self.assertEqual(
            (await configure(flow['flow_id'], {'bridge_key': 'x' * 32}))['errors'], {'base': 'invalid_auth'}
        )
        self.assertEqual((await configure(flow['flow_id'], {'bridge_key': KEY}))['reason'], 'reauth_successful')

    async def test_obsolete_alarm_key_entities_are_removed(self):
        from homeassistant.helpers import entity_registry as er

        registry = er.async_get(self.hass)
        registry.async_get_or_create('binary_sensor', 'dsc_direct', 'dsc_direct_fault_622', config_entry=self.entry)
        await self.hass.config_entries.async_reload(self.entry.entry_id)
        self.assertIsNone(registry.async_get_entity_id('binary_sensor', 'dsc_direct', 'dsc_direct_fault_622'))


if __name__ == '__main__':
    unittest.main()
