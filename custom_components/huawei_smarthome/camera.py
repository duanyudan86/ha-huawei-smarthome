"""Generic Home Assistant camera registration for product adapters."""

from __future__ import annotations

from typing import Any

from homeassistant.components.camera import Camera, CameraEntityFeature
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
        HuaweiAdapterCamera(context, spec)
        for context, spec in iter_specs(entry.runtime_data, "camera")
    )


class HuaweiAdapterCamera(AdapterEntityMixin, Camera):
    def __init__(self, context: Any, spec: Any) -> None:
        Camera.__init__(self)
        self._init_adapter_entity(context, spec)
        self._attr_supported_features = CameraEntityFeature(0)

    async def async_camera_image(
        self,
        width: int | None = None,
        height: int | None = None,
    ) -> bytes | None:
        del width, height
        image = await self._run_action("snapshot", {})
        if isinstance(image, (bytes, bytearray)):
            return bytes(image)
        return None
