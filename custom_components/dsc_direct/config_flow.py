import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector
from . import fetch, DOMAIN

class Flow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION=1
    async def async_step_user(self,user_input=None):
        await self.async_set_unique_id('local_dsc_direct')
        self._abort_if_unique_id_configured()
        errors={}
        if user_input is not None:
            try:
                user_input['host']=user_input['host'].lower().strip().replace('_','-')
                await fetch(self.hass,user_input['bridge_key'],'',user_input['host'])
            except Exception:
                errors['base']='cannot_connect'
            else:
                return self.async_create_entry(title='DSC Direct',data=user_input)
        return self.async_show_form(step_id='user',data_schema=vol.Schema({vol.Required('host'):str,vol.Required('bridge_key'):selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))}),errors=errors)
