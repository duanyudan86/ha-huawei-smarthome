"""Product adapter for Huawei ZG0I (OSLO-BS1 智能开关).

Note on the cached Profile: ``ZG0I.json`` describes the 1-key wireless model
(``switch1`` + ``mode1`` + ``button1``), while the physical device reports
``switch1``/``switch2``/``switch3``, ``backlight``, ``childLockSwitch`` and
``memorySwitch``.  The runtime service map is authoritative here, so the
adapter keys off ``context.has_service`` and only uses the Profile to confirm
writability.  This keeps a 1-key unit working (one unnamed switch entity) and
a 3-key unit working (three named switch entities).

Deliberately not exposed:

* ``brightness.brightness`` / ``backlight`` brightness — indicator brightness,
  not a dimmer for the relay output.
* ``mode1/2/3.mode``, ``scene``, ``button1`` — key mode and scene bookkeeping,
  configured from the vendor app.
* ``faultDetection`` / ``commonFaultDetection`` — the two services disagree on
  this unit (one reports 正常, the other 异常), so exposing an alarm would be
  guessing; left for a later, device-verified iteration.
* ``reboot`` / ``update`` / ``mesh.capacity`` — maintenance.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_SWITCH_SIDS = ("switch1", "switch2", "switch3")
_DIGITS = "一二三"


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


def _switch(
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
        state=lambda ctx, _sid=sid: {"is_on": _bool(ctx.value(_sid, "on"))},
        metadata=metadata,
        actions={"turn_on": turn_on, "turn_off": turn_off},
    )


class ProductZG0IAdapter:
    """OSLO-BS1 智能开关 (ZG0I)."""

    prod_id = "ZG0I"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        if context.profile is None or not context.has_service("switch1"):
            return ()

        relays = [sid for sid in _SWITCH_SIDS if context.has_service(sid)]
        entities: list[EntitySpec] = []
        for index, sid in enumerate(relays):
            entities.append(
                _switch(
                    sid,
                    sid,
                    "开关" if len(relays) == 1 else f"开关{_DIGITS[index]}",
                )
            )

        if context.has_service("childLockSwitch"):
            entities.append(
                _switch(
                    "childLockSwitch",
                    "key_lock",
                    "按键锁定",
                    category="config",
                )
            )
        if context.has_service("backlight"):
            entities.append(
                _switch(
                    "backlight",
                    "indicator_light",
                    "指示灯",
                    category="config",
                )
            )
        if context.has_service("memorySwitch"):
            entities.append(
                _switch(
                    "memorySwitch",
                    "power_loss_memory",
                    "断电记忆",
                    category="config",
                )
            )
        return tuple(entities)


ADAPTER = ProductZG0IAdapter()