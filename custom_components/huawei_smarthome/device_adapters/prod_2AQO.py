"""DALEN 2i main light and H5 controls (2AQO)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import time
from typing import Any

from .api import EntitySpec
from .context import DeviceContext


def _field(
    profile: Mapping[str, Any], sid: str, name: str
) -> Mapping[str, Any] | None:
    for service in profile.get("services", ()):
        if not isinstance(service, Mapping) or service.get("serviceId") != sid:
            continue
        for field in service.get("characteristics", ()):
            if isinstance(field, Mapping) and field.get("characteristicName") == name:
                return field
    return None


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else number


def _bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        if value.strip().casefold() in {"1", "true", "on"}:
            return True
        if value.strip().casefold() in {"0", "false", "off"}:
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return None


def _range(field: Mapping[str, Any] | None) -> tuple[float, float] | None:
    if field is None:
        return None
    minimum = _number(field.get("min"))
    maximum = _number(field.get("max"))
    if minimum is None or maximum is None or maximum <= minimum:
        return None
    return float(minimum), float(maximum)


def _payload_number(value: Any, field: Mapping[str, Any]) -> Any:
    number = _number(value)
    if number is None:
        return value
    if str(field.get("characteristicType") or "").casefold() in {
        "int",
        "integer",
        "enum",
    }:
        return int(round(number))
    return number


def _device_brightness_to_ha(value: Any, field: Mapping[str, Any]) -> int | None:
    number = _number(value)
    value_range = _range(field)
    if number is None or value_range is None:
        return None
    minimum, maximum = value_range
    number = min(max(float(number), minimum), maximum)
    return round(1 + (number - minimum) * 254 / (maximum - minimum))


def _ha_brightness_to_device(value: Any, field: Mapping[str, Any]) -> Any:
    number = _number(value)
    value_range = _range(field)
    if number is None or value_range is None:
        raise ValueError("2AQO brightness range is missing from the Profile")
    minimum, maximum = value_range
    number = min(max(float(number), 1.0), 255.0)
    raw = minimum + (number - 1) * (maximum - minimum) / 254
    return _payload_number(raw, field)


async def _turn_on(context: DeviceContext, data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 1})
    if data.get("brightness") is not None:
        field = _field(context.profile or {}, "brightness", "brightness")
        if field is not None:
            await context.async_send_service(
                "brightness",
                {"brightness": _ha_brightness_to_device(data["brightness"], field)},
            )


async def _turn_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 0})


_MODES = ("无极调光", "美妆补光", "自拍补光")
_NIGHT = "夜灯模式"
_OFF = "已关闭"
_REPORT_TIMEOUT = 5.0
_OFF_SETTLE = 1.1


async def _wait_report(predicate, message):
    # Only inspect the local DeviceContext. Never poll the Huawei cloud.
    deadline = asyncio.get_running_loop().time() + _REPORT_TIMEOUT
    while not predicate():
        if asyncio.get_running_loop().time() >= deadline:
            raise RuntimeError(message)
        await asyncio.sleep(0.1)


def _mode_state(d):
    # switch is the whole lamp. Its last mode may survive power-off.
    power = _bool(d.value("switch", "on"))
    night = _bool(d.value("backlight", "on"))
    raw = _number(d.value("lightMode", "mode"))
    option = None
    if power is False and night is False:
        option = _OFF
    elif night is True and (power is False or raw == 0):
        option = _NIGHT
    elif power is True and raw in (1, 2, 3):
        option = _MODES[int(raw) - 1]
    return {"current_option": option}


def _extra_specs() -> tuple[EntitySpec, ...]:
    # Huawei 2AQO/h5_001/js/index.js and sdk/tableLamp/js/sdk.js.
    # The device reports these services even though the public Profile omits them.
    def ready(sid, *fields):
        return lambda d: d.available and d.has_service(sid) and all(
            d.value(sid, k) is not None for k in fields
        )

    def level(d):
        value = _number(d.value("backlight", "brightness"))
        if value not in (0, 1, 2):
            raise ValueError("尚未收到有效的夜灯档位")
        return int(value)

    def toggle(sid, field, enabled):
        async def send(d, data):
            payload = {field: int(enabled)}
            if sid == "backlight":
                payload["brightness"] = level(d)
            await d.async_send_service(sid, payload)
        return send

    def choice(key, name, sid, field, labels, offset):
        def state(d):
            raw = _number(d.value(sid, field))
            option = labels[int(raw) - offset] if raw in range(offset, offset + len(labels)) else None
            return {"current_option": option}

        async def select(d, data):
            payload = {field: labels.index(data["option"]) + offset}
            if sid == "backlight":
                on = _bool(d.value(sid, "on"))
                if on is None:
                    raise ValueError("尚未收到夜灯开关状态")
                payload["on"] = int(on)
            await d.async_send_service(sid, payload)

        return EntitySpec(
            platform="select", key=key, name=name, state=state,
            metadata={"options": labels}, actions={"select_option": select},
            availability=ready(sid, "on" if sid == "backlight" else field),
        )

    async def select_mode(d, data):
        option = data["option"]
        if option in _MODES:
            await d.async_send_service("lightMode", {"mode": _MODES.index(option) + 1})
        elif option == _OFF:
            await _turn_off(d, {})
        elif option == _NIGHT:
            if _mode_state(d)["current_option"] == _NIGHT:
                return
            # Validate before changing power. Night-on alone can leave the main light on.
            brightness = level(d)
            switching = _mode_state(d)["current_option"] != _OFF
            if switching:
                await _turn_off(d, {})
                # A command ACK can precede both reports. Keep opposite backlight
                # changes apart: the client discards same-timestamp updates.
                await _wait_report(
                    lambda: _mode_state(d)["current_option"] == _OFF,
                    "未收到整灯与夜灯关闭回报，已停止切换",
                )
                await asyncio.sleep(_OFF_SETTLE)
                if not d.available or _mode_state(d)["current_option"] != _OFF:
                    raise RuntimeError("关灯后设备状态已变化，已停止切换")
            try:
                await d.async_send_service("backlight", {"on": 1, "brightness": brightness})
            except Exception as error:
                if switching:
                    raise RuntimeError("已发送关灯指令，但未确认夜灯开启，请检查台灯状态") from error
                raise
            await _wait_report(
                lambda: _mode_state(d)["current_option"] == _NIGHT
                and _number(d.value("backlight", "brightness")) == brightness,
                "未收到夜灯模式及档位回报，请检查台灯状态",
            )
        else:
            raise ValueError("未知灯光模式")

    def clock(field, name):
        async def write(d, data):
            value = data["value"]
            if not isinstance(value, time) or value.second or value.microsecond or value.tzinfo is not None:
                raise ValueError("唤醒时间必须精确到分钟")
            minutes = value.hour * 60 + value.minute
            await d.async_send_service("nightWakeup", {field: minutes})

        def read(d):
            m = _number(d.value("nightWakeup", field))
            if not isinstance(m, int) or not 0 <= m <= 1440:
                return {"native_value": None}
            return {"native_value": time(m // 60 % 24, m % 60)}

        return EntitySpec(
            platform="time", key="wake_" + field, name=name, state=read,
            metadata={"entity_category": "config"},
            actions={"set_value": write}, availability=ready("nightWakeup", field),
        )

    return (
        EntitySpec(
            platform="light", key="night_light", name="夜灯",
            state=lambda d: {"is_on": _bool(d.value("backlight", "on")), "color_mode": "onoff"},
            metadata={"supported_color_modes": {"onoff"}},
            actions={key: toggle("backlight", "on", on)
                     for key, on in (("turn_on", True), ("turn_off", False))},
            availability=ready("backlight", "brightness", "on"),
        ),
        choice("night_level", "夜灯亮度", "backlight", "brightness", ("暗", "中", "亮"), 0),
        EntitySpec(
            platform="select", key="lamp_mode", name="灯光模式", state=_mode_state,
            metadata={"options": (*_MODES, _NIGHT, _OFF)},
            actions={"select_option": select_mode},
            availability=lambda d: d.available and (
                d.has_service("lightMode") or _mode_state(d)["current_option"] is not None
            ),
        ),
        EntitySpec(
            platform="switch", key="night_wakeup", name="夜灯唤醒",
            metadata={"entity_category": "config"},
            state=lambda d: {"is_on": _bool(d.value("nightWakeup", "enable"))},
            actions={key: toggle("nightWakeup", "enable", on)
                     for key, on in (("turn_on", True), ("turn_off", False))},
            availability=ready("nightWakeup", "enable"),
        ),
        clock("start", "唤醒开始时间"),
        clock("end", "唤醒停止时间"),
    )


class Product2AQOAdapter:
    """DALEN Smart table lamp 2i (DL-01W)."""

    prod_id = "2AQO"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        profile = context.profile
        if profile is None:
            return ()
        switch = _field(profile, "switch", "on")
        if switch is None:
            return ()

        brightness = _field(profile, "brightness", "brightness")
        brightness_range = _range(brightness)
        mode = "brightness" if brightness_range is not None else "onoff"

        def light_state(device: DeviceContext) -> Mapping[str, Any]:
            return {
                "is_on": _bool(device.value("switch", "on")),
                "brightness": (
                    _device_brightness_to_ha(
                        device.value("brightness", "brightness"), brightness or {}
                    )
                    if brightness_range is not None
                    else None
                ),
                "color_mode": mode,
            }

        return (
            EntitySpec(
                platform="light",
                key="light",
                name="台灯",
                state=light_state,
                metadata={"supported_color_modes": {mode}},
                actions={"turn_on": _turn_on, "turn_off": _turn_off},
            ),
            *_extra_specs(),
        )


ADAPTER = Product2AQOAdapter()
