"""Config flow for XGIMI PJLink: only host and port are needed.

The form is filled in with a projector that answers a PJLink search on the local network,
when there is one.
"""
from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import network
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback

from .const import (
    CONF_OFF_SCAN_INTERVAL,
    CONF_SCAN_INTERVAL,
    DEFAULT_NAME,
    DEFAULT_OFF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .pjlink import DEFAULT_PORT, Discovered, PJLinkClient, PJLinkError, search

USER_SCHEMA = vol.Schema({
    vol.Required(CONF_HOST): str,
    vol.Required(CONF_PORT, default=DEFAULT_PORT): int,
})


async def async_discover(hass: HomeAssistant) -> list[Discovered]:
    """Projectors that answer a PJLink search on the networks Home Assistant is on."""
    broadcast = await network.async_get_ipv4_broadcast_addresses(hass)
    return await search([str(address) for address in broadcast])


class XgimiPJLinkConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def _found(self) -> dict[str, Any] | None:
        """Address of a projector on the network that is not set up yet."""
        configured = {entry.data[CONF_HOST] for entry in self._async_current_entries()}
        for projector in await async_discover(self.hass):
            if projector.host not in configured:
                return {CONF_HOST: projector.host, CONF_PORT: DEFAULT_PORT}
        return None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            # also catches an entry that was moved to this address by "Reconfigure"
            self._async_abort_entries_match(
                {CONF_HOST: user_input[CONF_HOST], CONF_PORT: user_input[CONF_PORT]})
            try:
                await PJLinkClient(user_input[CONF_HOST], user_input[CONF_PORT]).get_power()
            except PJLinkError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(f"{user_input[CONF_HOST]}:{user_input[CONF_PORT]}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=DEFAULT_NAME, data=user_input)
        if user_input is None:
            user_input = await self._found()
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the IP address or port of an existing projector."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            address = (user_input[CONF_HOST], user_input[CONF_PORT])
            for other in self._async_current_entries():
                if other.entry_id != entry.entry_id and address == (
                        other.data.get(CONF_HOST), other.data.get(CONF_PORT)):
                    return self.async_abort(reason="already_configured")
            try:
                await PJLinkClient(*address).get_power()
            except PJLinkError:
                errors["base"] = "cannot_connect"
            else:
                # A loaded entry reloads itself through its update listener. One that
                # never loaded (the old address stopped answering) has no listener yet.
                reloads_itself = entry.state is ConfigEntryState.LOADED
                self.hass.config_entries.async_update_entry(
                    entry, data={**entry.data, **user_input})
                if not reloads_itself:
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_abort(reason="reconfigure_successful")
        if user_input is None:
            # after an address change the projector answers the search from its new one
            user_input = await self._found() or dict(entry.data)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return XgimiPJLinkOptionsFlow()


class XgimiPJLinkOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        opts = self.config_entry.options
        schema = vol.Schema({
            vol.Required(CONF_SCAN_INTERVAL,
                         default=opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)):
                vol.All(int, vol.Range(min=5, max=300)),
            vol.Required(CONF_OFF_SCAN_INTERVAL,
                         default=opts.get(CONF_OFF_SCAN_INTERVAL, DEFAULT_OFF_SCAN_INTERVAL)):
                vol.All(int, vol.Range(min=5, max=600)),
        })
        return self.async_show_form(step_id="init", data_schema=schema)
