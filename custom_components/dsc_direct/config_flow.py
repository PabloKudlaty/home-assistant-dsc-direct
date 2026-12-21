import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector
from . import fetch, DOMAIN
from .api import (
    BridgeAuthenticationError,
    BridgeError,
    BridgeProtocolError,
    normalize_host,
    validate_key,
)


def _schema(default_host=None, default_key=None):
    fields = {
        vol.Required('host', default=default_host): str,
        vol.Required('bridge_key', default=default_key): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
    }
    return vol.Schema(fields)


async def _validate(hass, user_input):
    try:
        host = normalize_host(user_input.get('host'))
        key = validate_key(user_input.get('bridge_key'))
    except ValueError as exc:
        return None, str(exc)
    try:
        await fetch(hass, key, '', host)
    except BridgeAuthenticationError:
        return None, 'invalid_key'
    except BridgeProtocolError:
        return None, 'invalid_response'
    except BridgeError:
        return None, 'cannot_connect'
    return {'host': host, 'bridge_key': key}, None

class Flow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION=1
    async def async_step_user(self,user_input=None):
        await self.async_set_unique_id('local_dsc_direct')
        self._abort_if_unique_id_configured()
        errors={}
        if user_input is not None:
            data, error = await _validate(self.hass, user_input)
            if error:
                errors['base'] = error
            else:
                return self.async_create_entry(title='DSC Direct', data=data)
        return self.async_show_form(
            step_id='user',
            data_schema=_schema(),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        errors = {}
        if user_input is not None:
            data, error = await _validate(self.hass, user_input)
            if error:
                errors['base'] = error
            else:
                return self.async_update_reload_and_abort(entry, data_updates=data)
        return self.async_show_form(
            step_id='reconfigure',
            data_schema=_schema(
                entry.data.get('host', 'local-dsc-direct'),
                entry.data.get('bridge_key'),
            ),
            errors=errors,
        )
