"""Generic Home Assistant time registration for product adapters."""

from __future__ import annotations

from datetime import time
from typing import Any

from homeassistant.components.time import TimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity_helpers import AdapterEntityMixin, iter_specs


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    del hass
    async_add_entities(
        HuaweiAdapterTime(context, spec)
        for context, spec in iter_specs(entry.runtime_data, "time")
    )


class HuaweiAdapterTime(AdapterEntityMixin, TimeEntity):
    """A time entity whose adapter handles validation and conversion."""

    def __init__(self, context: Any, spec: Any) -> None:
        self._init_adapter_entity(context, spec)

    @property
    def native_value(self) -> time | None:
        return self._state_value("native_value")

    async def async_set_value(self, value: time) -> None:
        await self._run_action("set_value", {"value": value})
