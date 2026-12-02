"""Product adapter for Huawei 2BDD (BL2216R 单色温灯带调光驱动器).

Profile (cached from the cloud, 2BDD.json):

  switch.on              bool RW  enum 0 关 / 1 开
  brightness.brightness  int  RW  min 1  max 100  step 1

The cloud range is 1..100 (percent), not HA's 0..255, so the adapter scales
both ways and clamps to the declared range.  The device also reports
``fadeTime`` / ``lightCurveSetting`` / ``diagnosis`` / ``deviceLabel``, which
the Profile does not declare; those are deliberately left out (no verified
write contract, and they add nothing to everyday control).

Exposed: one ``light`` entity (brightness dimmable, on/off).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_DEVICE_MIN = 1.0
_DEVICE_MAX = 100.0


def _service(profile: Mapping[str, Any] | None, sid: str) -> Mapping[str, Any] | None:
    for service in (profile or {}).get("services", ()):
        if isinstance(service, Mapping) and service.get("serviceId") == sid:
            return service
    return None


def _field(
    profile: Mapping[str, Any] | None,
    sid: str,
    name: str,
) -> Mapping[str, Any] | None:
    service = _service(profile, sid)
    if service is None:
        return None
    for characteristic in service.get("characteristics", ()):
        if (
            isinstance(characteristic, Mapping)
            and characteristic.get("characteristicName") == name
        ):
            return characteristic
    return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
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


def _range(profile: Mapping[str, Any] | None) -> tuple[float, float]:
    """Return the cloud brightness range, falling back to the known 1..100."""

    field = _field(profile, "brightness", "brightness") or {}
    low = _number(field.get("min"))
    high = _number(field.get("max"))
    if low is None or high is None or high <= low:
        return _DEVICE_MIN, _DEVICE_MAX
    return low, high


def _to_ha(value: Any, profile: Mapping[str, Any] | None) -> int | None:
    number = _number(value)
    if number is None:
        return None
    low, high = _range(profile)
    number = min(max(number, low), high)
    return round((number - low) * 255 / (high - low))


def _to_device(value: Any, profile: Mapping[str, Any] | None) -> int:
    number = _number(value)
    if number is None:
        raise ValueError("brightness must be a number")
    low, high = _range(profile)
    number = min(max(number, 0.0), 255.0)
    return round(low + number * (high - low) / 255)


async def _turn_on(context: DeviceContext, data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 1})
    if data.get("brightness") is not None:
        await context.async_send_service(
            "brightness",
            {"brightness": _to_device(data["brightness"], context.profile)},
        )


async def _turn_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 0})


class Product2BDDAdapter:
    """BL2216R 单色温灯带调光驱动器 (2BDD)."""

    prod_id = "2BDD"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        profile = context.profile
        if profile is None or not context.has_service("switch"):
            return ()
        if _field(profile, "switch", "on") is None:
            return ()

        dimmable = (
            context.has_service("brightness")
            and _field(profile, "brightness", "brightness") is not None
        )
        modes = {"brightness"} if dimmable else {"onoff"}

        def light_state(device: DeviceContext) -> Mapping[str, Any]:
            is_on = _bool(device.value("switch", "on"))
            return {
                "is_on": is_on,
                "brightness": (
                    _to_ha(device.value("brightness", "brightness"), profile)
                    if dimmable
                    else None
                ),
                "color_mode": "brightness" if dimmable else "onoff",
            }

        return (
            EntitySpec(
                platform="light",
                key="light",
                name="灯",
                state=light_state,
                metadata={"supported_color_modes": modes},
                actions={"turn_on": _turn_on, "turn_off": _turn_off},
            ),
        )


ADAPTER = Product2BDDAdapter()