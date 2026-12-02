"""Product adapter for Huawei ZG0W (射灯 / Spot Lamp).

Profile (ZG0W.json) declares exactly one service:

  switch.on  bool RW  enum 0 关 / 1 开

The device is a plain smart spotlight coming through a gateway as a virtual
device (``protocolType: VirtualDevice``).  No brightness, colour or
colour-temperature characteristic exists, so the adapter exposes a bare
on/off light and refuses any colour argument instead of silently dropping it.

Exposed: one ``light`` entity (on/off).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext


def _bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        token = value.strip().casefold()
        if token in {"1", "true", "on"}:
            return True
        if token in {"0", "false", "off"}:
            return False
        return None
    if isinstance(value, (int, float)):
        return value != 0
    return None


async def _turn_on(_context: DeviceContext, data: Mapping[str, Any]) -> None:
    if any(
        data.get(key) is not None
        for key in ("brightness", "color_temp_kelvin", "rgb_color")
    ):
        raise ValueError("ZG0W only supports on/off")
    await _context.async_send_service("switch", {"on": 1})


async def _turn_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 0})


class ProductZG0WAdapter:
    """射灯 Spot Lamp (ZG0W)."""

    prod_id = "ZG0W"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        if context.profile is None or not context.has_service("switch"):
            return ()

        def light_state(device: DeviceContext) -> Mapping[str, Any]:
            return {
                "is_on": _bool(device.value("switch", "on")),
                "color_mode": "onoff",
            }

        return (
            EntitySpec(
                platform="light",
                key="light",
                name="灯",
                state=light_state,
                metadata={"supported_color_modes": {"onoff"}},
                actions={"turn_on": _turn_on, "turn_off": _turn_off},
            ),
        )


ADAPTER = ProductZG0WAdapter()