"""Dalen smart desk lamp 3 Max (DL-33WS), Huawei product 2QYA."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .api import EntitySpec

if TYPE_CHECKING:
    from .context import DeviceContext


_MODES = {100: "读写", 101: "阅屏", 102: "光配方"}
# The night light uses an inverted enum, not the main bulb's percentage.
_NIGHT_LEVELS = {0: 255, 1: 170, 2: 85}


def _read(ctx: DeviceContext, sid: str, field: str, low: int, high: int) -> int | None:
    raw = ctx.value(sid, field)
    try:
        value = int(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if low <= value <= high else None


def _power(ctx: DeviceContext, sid: str) -> bool | None:
    on = _read(ctx, sid, "on", 0, 1)
    return bool(on) if on is not None else None


def _main_state(ctx):
    percent = _read(ctx, "brightness", "brightness", 1, 100)
    # The quick menu uses switch/on. A mainSwitch=0 write was acknowledged
    # but the DL-33WS continued to report mainSwitch=1 and remained on.
    on = _power(ctx, "switch")
    return {
        "is_on": on,
        "brightness": round(percent * 255 / 100) if percent is not None else None,
        "color_temp_kelvin": _read(ctx, "cct", "colorTemperature", 3000, 5000),
        "color_mode": "color_temp",
    }


async def _main_on(ctx, data):
    level = data.get("brightness")
    kelvin = data.get("color_temp_kelvin")
    if level is not None and not 1 <= level <= 255:
        raise ValueError("Brightness must be in 1..255")
    if kelvin is not None and not 3000 <= kelvin <= 5000:
        raise ValueError("Color temperature must be in 3000..5000 K")
    if _power(ctx, "switch") is not True:
        await ctx.async_send_service("switch", {"on": 1})
    if level is not None:
        percent = max(1, round(level * 100 / 255))
        await ctx.async_send_service("brightness", {"brightness": percent})
    if kelvin is not None:
        await ctx.async_send_service("cct", {"colorTemperature": int(kelvin)})


async def _main_off(ctx, data):
    await ctx.async_send_service("switch", {"on": 0})


def _night_state(ctx):
    level = _read(ctx, "nightLightSwitch", "brightness", 0, 2)
    return {
        "is_on": _power(ctx, "nightLightSwitch"),
        "brightness": _NIGHT_LEVELS.get(level),
        "color_mode": "brightness",
    }


async def _night_on(ctx, data):
    level = data.get("brightness")
    body = {"on": 1}
    if level is not None:
        if not 1 <= level <= 255:
            raise ValueError("Brightness must be in 1..255")
        body["brightness"] = min(
            _NIGHT_LEVELS, key=lambda n: abs(_NIGHT_LEVELS[n] - level)
        )
    await ctx.async_send_service("nightLightSwitch", body)


async def _night_off(ctx, data):
    await ctx.async_send_service("nightLightSwitch", {"on": 0})


def _mode_state(ctx):
    return {"current_option": _MODES.get(_read(ctx, "lightMode", "mode", 100, 102))}


async def _select_mode(ctx, data):
    for code, label in _MODES.items():
        if label == data["option"]:
            await ctx.async_send_service("lightMode", {"mode": code})
            return
    raise ValueError("Unsupported lighting mode")


def _switch(sid: str, name: str) -> EntitySpec:
    # Only change the flag. Preserve the reminder duration and delay setting.
    async def turn_on(ctx, data):
        await ctx.async_send_service(sid, {"on": 1})

    async def turn_off(ctx, data):
        await ctx.async_send_service(sid, {"on": 0})

    return EntitySpec(
        platform="switch",
        key=sid,
        name=name,
        state=lambda ctx: {"is_on": _power(ctx, sid)},
        actions={"turn_on": turn_on, "turn_off": turn_off},
    )


class Dalen3MaxAdapter:
    prod_id = "2QYA"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        specs = []
        if all(context.has_service(sid) for sid in ("switch", "brightness", "cct")):
            specs.append(
                EntitySpec(
                    platform="light",
                    key="main_light",
                    name="灯光总控",
                    state=_main_state,
                    metadata={
                        "supported_color_modes": {"color_temp"},
                        "min_color_temp_kelvin": 3000,
                        "max_color_temp_kelvin": 5000,
                    },
                    actions={"turn_on": _main_on, "turn_off": _main_off},
                )
            )
        if context.has_service("nightLightSwitch"):
            specs.append(
                EntitySpec(
                    platform="light",
                    key="night_light",
                    name="夜灯",
                    state=_night_state,
                    metadata={"supported_color_modes": {"brightness"}},
                    actions={"turn_on": _night_on, "turn_off": _night_off},
                )
            )
        if context.has_service("lightMode"):
            specs.append(
                EntitySpec(
                    platform="select",
                    key="light_mode",
                    name="灯光模式",
                    state=_mode_state,
                    metadata={"options": tuple(_MODES.values())},
                    actions={"select_option": _select_mode},
                )
            )
        for sid, name in (("eyeRemind", "护眼提醒"), ("delayOff", "延时关灯")):
            if context.has_service(sid):
                specs.append(_switch(sid, name))
        return tuple(specs)


ADAPTER = Dalen3MaxAdapter()
