"""Product adapter for Huawei 2DB8 (BL8002R 双键86底盒开关模块).

Profile (2DB8.json):

  switch2.on / switch1.on  bool RW  enum "0" 关闭 / "1" 开启

Two independent relay outputs in one wall module.  The Profile lists
``switch2`` before ``switch1``, so the order is resolved explicitly instead
of trusting the JSON order.  The device also reports ``dryContactSetting``
and ``deviceLabel``; those are not in the Profile and are left out.

Exposed: two ``switch`` entities (开关一 / 开关二).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_SWITCH_SIDS = (("switch1", "开关一"), ("switch2", "开关二"))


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


def _writable(
    profile: Mapping[str, Any] | None,
    sid: str,
    name: str,
) -> bool:
    field = _field(profile, sid, name)
    if field is None:
        # Not declared in the Profile: still allow the command, the runtime
        # state proves the service exists.
        return True
    return "W" in str(field.get("method") or "")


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


def _action(sid: str, value: int):
    async def send(context: DeviceContext, _data: Mapping[str, Any]) -> None:
        if not _writable(context.profile, sid, "on"):
            raise ValueError(f"Profile does not permit writing {sid}.on")
        await context.async_send_service(sid, {"on": value})

    return send


class Product2DB8Adapter:
    """BL8002R 双键86底盒开关模块 (2DB8)."""

    prod_id = "2DB8"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        if context.profile is None:
            return ()

        entities: list[EntitySpec] = []
        for sid, name in _SWITCH_SIDS:
            if not context.has_service(sid):
                continue

            def state(device: DeviceContext, _sid: str = sid) -> Mapping[str, Any]:
                return {"is_on": _bool(device.value(_sid, "on"))}

            entities.append(
                EntitySpec(
                    platform="switch",
                    key=sid,
                    name=name,
                    state=state,
                    actions={
                        "turn_on": _action(sid, 1),
                        "turn_off": _action(sid, 0),
                    },
                )
            )
        return tuple(entities)


ADAPTER = Product2DB8Adapter()