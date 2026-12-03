"""Polling coordinator. Only POWR is queried while the projector is off."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_OFF_SCAN_INTERVAL,
    CONF_SCAN_INTERVAL,
    DEFAULT_INPUTS,
    DEFAULT_OFF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .pjlink import (
    POWER_ON,
    POWER_WARMING,
    PJLinkAuthError,
    PJLinkClient,
    PJLinkCommandError,
    PJLinkError,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class ProjectorState:
    power: str = "0"
    input: str | None = None
    muted: bool | None = None
    lamp_hours: int | None = None
    errors: str | None = None


@dataclass
class ProjectorInfo:
    name: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    serial: str | None = None
    sw_version: str | None = None
    inputs: list[str] = field(default_factory=list)
    fetched: bool = False


class PJLinkCoordinator(DataUpdateCoordinator[ProjectorState]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: PJLinkClient) -> None:
        self.on_interval = timedelta(
            seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        self.off_interval = timedelta(
            seconds=entry.options.get(CONF_OFF_SCAN_INTERVAL, DEFAULT_OFF_SCAN_INTERVAL))
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=self.on_interval,
        )
        self.client = client
        self.info = ProjectorInfo(inputs=list(DEFAULT_INPUTS))

    @property
    def is_on(self) -> bool:
        return self.data is not None and self.data.power in (POWER_ON, POWER_WARMING)

    async def _optional(self, coro):
        """Run a query whose failure (ERRn) is not fatal."""
        try:
            return await coro
        except PJLinkCommandError as err:
            _LOGGER.debug("%s", err)
            return None

    async def _fetch_info(self) -> None:
        c = self.client
        self.info.name = await self._optional(c.get_name())
        self.info.manufacturer = await self._optional(c.get_manufacturer())
        self.info.model = await self._optional(c.get_product()) or await self._optional(c.get_info())
        self.info.serial = await self._optional(c.get_serial())
        self.info.sw_version = await self._optional(c.get_software_version())
        inputs = await self._optional(c.get_inputs())
        if inputs:
            self.info.inputs = sorted(set(self.info.inputs) | set(inputs))
        self.info.fetched = True

    async def _async_update_data(self) -> ProjectorState:
        c = self.client
        try:
            state = ProjectorState(power=await c.get_power())
            if state.power not in (POWER_ON, POWER_WARMING):
                self.update_interval = self.off_interval
                return state
            self.update_interval = self.on_interval
            if not self.info.fetched:
                await self._fetch_info()
            state.input = await self._optional(c.get_input())
            if state.input and state.input not in self.info.inputs:
                self.info.inputs = sorted({*self.info.inputs, state.input})
            state.muted = await self._optional(c.get_mute())
            lamps = await self._optional(c.get_lamps())
            if lamps:
                state.lamp_hours = lamps[0][0]
            state.errors = await self._optional(c.get_errors())
            return state
        except PJLinkAuthError as err:
            raise UpdateFailed(f"authentication: {err}") from err
        except PJLinkError as err:
            raise UpdateFailed(str(err)) from err
