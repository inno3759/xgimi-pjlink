"""Polling coordinator. Only POWR is queried while the projector is off."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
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
    POWER_CHANGE_SCAN_INTERVAL,
    POWER_CHANGE_WINDOW,
)
from .pjlink import (
    POWER_ON,
    POWER_WARMING,
    InputTracker,
    PJLinkAuthError,
    PJLinkClient,
    PJLinkCommandError,
    PJLinkError,
    PJLinkUnreachable,
    input_name,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class ProjectorState:
    power: str = "0"
    input: str | None = None
    picture_muted: bool | None = None
    resolution: str | None = None
    lamp_hours: int | None = None
    errors: str | None = None


@dataclass
class ProjectorInfo:
    name: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    serial: str | None = None
    sw_version: str | None = None
    mac: str | None = None
    inputs: list[str] = field(default_factory=list)
    input_names: dict[str, str] = field(default_factory=dict)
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
        self.tracker = InputTracker()
        self._power_target: str | None = None
        self._power_deadline = 0.0
        self._missed_polls = 0

    @property
    def is_on(self) -> bool:
        return self.data is not None and self.data.power in (POWER_ON, POWER_WARMING)

    def source_name(self, code: str) -> str:
        """The projector's own name for an input, else 'HDMI1'."""
        return self.info.input_names.get(code) or input_name(code)

    async def async_set_power(self, on: bool) -> None:
        """Send the power command, then poll quickly until the projector shows it."""
        try:
            await self.client.set_power(on)
        except PJLinkCommandError as err:
            # in standby the firmware answers "power off" with ERR3: it is already off
            if on or err.code != "ERR3":
                raise
        self._power_target = "1" if on else "0"
        self._power_deadline = self.hass.loop.time() + POWER_CHANGE_WINDOW
        await self.async_refresh()

    async def async_select_input(self, code: str) -> None:
        await self.client.set_input(code)
        self.tracker.selected(code)
        await self.async_refresh()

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
        self.info.mac = await c.get_mac()
        inputs = await self._optional(c.get_inputs())
        if inputs:
            self.info.inputs = sorted(set(self.info.inputs) | set(inputs))
        for code in self.info.inputs:
            if name := await c.get_input_name(code):
                self.info.input_names[code] = name
        self.info.fetched = True

    def _interval(self, power: str, on: bool) -> timedelta:
        if self._power_target is not None:
            if power != self._power_target and self.hass.loop.time() < self._power_deadline:
                return timedelta(seconds=POWER_CHANGE_SCAN_INTERVAL)
            self._power_target = None
        return self.on_interval if on else self.off_interval

    def _power_change_pending(self) -> bool:
        return self._power_target is not None and self.hass.loop.time() < self._power_deadline

    async def _poll(self) -> ProjectorState:
        c = self.client
        power = await c.get_power()
        state = ProjectorState(power=power)
        on = power in (POWER_ON, POWER_WARMING)
        self.update_interval = self._interval(power, on)
        if self._power_target is not None and self.data is not None:
            # a power command is still taking effect; the other queries time out meanwhile
            return replace(self.data, power=power)
        if not on:
            self.tracker.reset()
            return state
        try:
            if not self.info.fetched:
                await self._fetch_info()
            reported = await self._optional(c.get_input())
            if reported and reported not in self.info.inputs:
                self.info.inputs = sorted({*self.info.inputs, reported})
            state.input = self.tracker.resolve(reported)
            mute = await self._optional(c.get_mute())
            state.picture_muted = mute[0] if mute else None
            lamps = await self._optional(c.get_lamps())
            if lamps:
                state.lamp_hours = lamps[0][0]
            state.errors = await self._optional(c.get_errors())
            state.resolution = await c.get_resolution()
        except PJLinkUnreachable as err:
            # it answered POWR but not the rest: busy with a power or input change
            if self.data is None:
                raise
            _LOGGER.debug("projector busy (%s); keeping the previous values", err)
            return replace(self.data, power=power,
                           input=self.tracker.resolve(self.data.input))
        return state

    async def _async_update_data(self) -> ProjectorState:
        try:
            state = await self._poll()
        except PJLinkAuthError as err:
            raise UpdateFailed(f"authentication: {err}") from err
        except (PJLinkUnreachable, PJLinkCommandError) as err:
            # No power state: no answer, or an error answer (the firmware answers ERR1 for
            # a moment while it goes to standby). One such poll is normal for this
            # firmware, and so are several in a row while a power command takes effect.
            self._missed_polls += 1
            pending = self._power_change_pending()
            if self.data is not None and (self._missed_polls < 2 or pending):
                _LOGGER.debug("no power state (%s); keeping the last one", err)
                return self.data
            if not pending:
                self._power_target = None
                self.update_interval = self.on_interval if self.is_on else self.off_interval
            if isinstance(err, PJLinkUnreachable):
                self.tracker.reset()        # it may come back on another input
            raise UpdateFailed(str(err)) from err
        except PJLinkError as err:
            raise UpdateFailed(str(err)) from err
        self._missed_polls = 0
        return state
