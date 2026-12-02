"""Product adapter for Huawei 2RCO (TDQ001 名豆之约智能通断器 2代).

Profile (2RCO.json):

  switch.on                bool RW  enum 1 开 / 0 关
  indicator.on             bool RW  enum 1 开 / 0 关         指示灯
  commonMemorySwitch.status enum RW 0 关 / 1 开 / 2 保持上次状态  断电记忆

The device drives a lamp through a relay, so the main entity is a ``switch``
(通断器 semantics) rather than a dimmable light: the Profile has no
brightness service.  The two configuration toggles are marked
``entity_category: config`` so they collapse under the device's configuration
section instead of cluttering the dashboard.

``timeSet.delayOff`` / ``timer`` / ``delay`` are not exposed: they need the
vendor's timer UI and their exact write semantics are unverified.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_MEMORY_OPTIONS = ("关", "开", "保持上次状态")
_MEMORY_VALUES = (0, 1, 2)


def _field(
    profile: Mapping[str, Any] | None,
    sid: str,
    name: str,
) -> Mapping[str, Any] | None:
    for service in (profile or {}).get("services", ()):
        if not isinstance(service, Mapping) or service.get("serviceId") != sid:
            continue
        for characteristic in service.get("characteristics", ()):
            if (
                isinstance(characteristic, Mapping)
                and characteristic.get("characteristicName") == name
            ):
                return characteristic
    return None


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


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


def _switch_entity(
    sid: str,
    key: str,
    name: str | None,
    *,
    category: str | None = None,
) -> EntitySpec:
    async def turn_on(context: DeviceContext, _data: Mapping[str, Any]) -> None:
        await context.async_send_service(sid, {"on": 1})

    async def turn_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
        await context.async_send_service(sid, {"on": 0})

    metadata: dict[str, Any] = {}
    if category:
        metadata["entity_category"] = category

    return EntitySpec(
        platform="switch",
        key=key,
        name=name,
        state=lambda ctx, _sid=sid: {
            "is_on": _bool(ctx.value(_sid, "on"))
        },
        metadata=metadata,
        actions={"turn_on": turn_on, "turn_off": turn_off},
    )


async def _select_memory(context: DeviceContext, data: Mapping[str, Any]) -> None:
    option = data.get("option")
    if option not in _MEMORY_OPTIONS:
        raise ValueError(f"unknown memory option: {option}")
    await context.async_send_service(
        "commonMemorySwitch",
        {"status": _MEMORY_VALUES[_MEMORY_OPTIONS.index(option)]},
    )


class Product2RCOAdapter:
    """TDQ001 名豆之约智能通断器 2代 (2RCO)."""

    prod_id = "2RCO"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        profile = context.profile
        if profile is None or not context.has_service("switch"):
            return ()

        entities: list[EntitySpec] = [_switch_entity("switch", "switch", "开关")]

        if context.has_service("indicator") and _field(
            profile, "indicator", "on"
        ) is not None:
            entities.append(
                _switch_entity(
                    "indicator", "indicator", "指示灯", category="config"
                )
            )

        if context.has_service("commonMemorySwitch") and _field(
            profile, "commonMemorySwitch", "status"
        ) is not None:

            def memory_state(device: DeviceContext) -> Mapping[str, Any]:
                value = _int(device.value("commonMemorySwitch", "status"))
                return {
                    "current_option": (
                        _MEMORY_OPTIONS[value] if value in _MEMORY_VALUES else None
                    )
                }

            entities.append(
                EntitySpec(
                    platform="select",
                    key="memory",
                    name="断电记忆",
                    state=memory_state,
                    metadata={
                        "options": list(_MEMORY_OPTIONS),
                        "entity_category": "config",
                    },
                    actions={"select_option": _select_memory},
                )
            )

        return tuple(entities)


ADAPTER = Product2RCOAdapter()