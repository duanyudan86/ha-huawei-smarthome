"""Product adapter for Huawei 2P5I (KM-PWM10-5CH 康茂智能调光灯带控制器).

Profile (2P5I.json):

  switch.on                  bool RW  enum 1 开 / 0 关
  brightness.brightness      int  RW  0..100 step 1  unit %
  cct.colorTemperature       int  RW  2700..6500 K
  colour.red/green/blue      int  RW  0..255
  colourMode.mode            enum RW  0 彩色 / 1 冷暖色 / 2 单色
  lightMode.mode             enum RW  0..8 预设场景（会客/休闲/观影/…）
  donotDisturb.on            bool RW  停电勿扰

The reported ``colour`` triplet stays at 255/255/255 while the strip is in
colour mode 2 (single colour), so RGB is only reported when colourMode says
彩色.  The same rule applies to the colour temperature: a stale value must
not override the active projection.

Exposed: one ``light`` entity with RGB, colour temperature and brightness.
Scene presets and the "停电勿扰" flag are not exposed by this adapter.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_MODE_RGB = 0
_MODE_CCT = 1
_MODE_SINGLE = 2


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


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    number = _number(value)
    return int(number) if number is not None else None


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


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _brightness_to_ha(value: Any) -> int | None:
    number = _number(value)
    if number is None:
        return None
    return round(_clamp(number, 0.0, 100.0) * 255 / 100)


def _brightness_to_device(value: Any) -> int:
    number = _number(value)
    if number is None:
        raise ValueError("brightness must be a number")
    return round(_clamp(number, 0.0, 255.0) * 100 / 255)


def _projection(context: DeviceContext) -> str | None:
    """Return the active HA colour projection for this product.

    HA rejects a ``color_mode`` that is not declared in
    ``supported_color_modes`` (``brightness`` is implied and filtered out when
    RGB/CCT are present), so 单色 must be reported through a declared mode.
    The device keeps reporting the real colour triplet in that mode (observed:
    255/255/255), which is exactly what RGB projection shows.
    """

    mode = _int(context.value("colourMode", "mode"))
    if mode == _MODE_RGB:
        return "rgb"
    if mode == _MODE_CCT:
        return "color_temp"
    if mode == _MODE_SINGLE:
        return "rgb"
    return None


async def _turn_on(context: DeviceContext, data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 1})
    if data.get("brightness") is not None:
        await context.async_send_service(
            "brightness",
            {"brightness": _brightness_to_device(data["brightness"])},
        )
    if data.get("rgb_color") is not None:
        red, green, blue = data["rgb_color"]
        await context.async_send_service("colourMode", {"mode": _MODE_RGB})
        await context.async_send_service(
            "colour",
            {"red": int(red), "green": int(green), "blue": int(blue)},
        )
    if data.get("color_temp_kelvin") is not None:
        field = _field(context.profile, "cct", "colorTemperature") or {}
        low = _number(field.get("min")) or 2700.0
        high = _number(field.get("max")) or 6500.0
        await context.async_send_service("colourMode", {"mode": _MODE_CCT})
        await context.async_send_service(
            "cct",
            {
                "colorTemperature": round(
                    _clamp(float(data["color_temp_kelvin"]), low, high)
                )
            },
        )


async def _turn_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 0})


class Product2P5IAdapter:
    """KM-PWM10-5CH 康茂智能调光灯带控制器 (2P5I)."""

    prod_id = "2P5I"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        profile = context.profile
        if profile is None or not context.has_service("switch"):
            return ()

        cct = _field(profile, "cct", "colorTemperature") or {}
        modes: set[str] = {"brightness"}
        if context.has_service("colour"):
            modes.add("rgb")
        if context.has_service("cct"):
            modes.add("color_temp")

        def light_state(device: DeviceContext) -> Mapping[str, Any]:
            projection = _projection(device)
            return {
                "is_on": _bool(device.value("switch", "on")),
                "brightness": _brightness_to_ha(
                    device.value("brightness", "brightness")
                ),
                "rgb_color": (
                    tuple(
                        _int(device.value("colour", channel))
                        for channel in ("red", "green", "blue")
                    )
                    if projection == "rgb"
                    else None
                ),
                "color_temp_kelvin": (
                    _int(device.value("cct", "colorTemperature"))
                    if projection == "color_temp"
                    else None
                ),
                "color_mode": projection,
            }

        return (
            EntitySpec(
                platform="light",
                key="light",
                name="灯",
                state=light_state,
                metadata={
                    "supported_color_modes": modes,
                    "min_color_temp_kelvin": cct.get("min"),
                    "max_color_temp_kelvin": cct.get("max"),
                },
                actions={"turn_on": _turn_on, "turn_off": _turn_off},
            ),
        )


ADAPTER = Product2P5IAdapter()