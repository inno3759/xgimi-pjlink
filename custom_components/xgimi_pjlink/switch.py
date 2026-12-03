"""Picture mute: blanks the image (AVMT 11/10). The firmware has no audio mute."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import PJLinkConfigEntry
from .entity import OnOnlyEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: PJLinkConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([PictureMuteSwitch(entry.runtime_data, entry, "picture_mute")])


class PictureMuteSwitch(OnOnlyEntity, SwitchEntity):
    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data
        return data.picture_muted if data else None

    async def _set(self, mute: bool) -> None:
        await self._send(self.coordinator.client.set_picture_mute(mute))
        await self.coordinator.async_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)
