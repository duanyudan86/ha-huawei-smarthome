"""720 Smart Air Purifier 3i (KJ400F-C400i), Huawei product 2M5L."""

from __future__ import annotations

from math import ceil, isfinite
from typing import TYPE_CHECKING

from .api import EntitySpec

if TYPE_CHECKING:
    from .context import DeviceContext


_MODES = {"手动": 0, "自动": 1, "睡眠": 2, "节能": 100}
_QUALITY = {0: "未知", 1: "优", 2: "良", 3: "差"}
_FAULTS = {
    0: "正常",
    100: "仓门盖未关闭",
    101: "滤芯寿命剩余10%",
    102: "滤芯寿命已耗尽",
}


def _number(ctx: DeviceContext, sid: str, field: str, maximum: float):
    try:
        value = float(ctx.value(sid, field))
    except (ValueError, TypeError, OverflowError):
        return None
    if not isfinite(value) or not 0 <= value <= maximum:
        return None
    return int(value) if value.is_integer() else value


def _fan_state(ctx):
    power = _number(ctx, "switch", "on", 1)
    mode = _number(ctx, "mode", "mode", 100)
    gear = _number(ctx, "fan", "gear", 4)
    # fan.gear is the remembered manual setting, not the motor speed in auto.
    speed = gear * 25 if mode == 0 and gear in (1, 2, 3, 4) else None
    return {
        "is_on": {0: False, 1: True}.get(power),
        "percentage": 0 if power == 0 else speed,
        "preset_mode": next((k for k, v in _MODES.items() if v == mode), None),
    }


async def _off(ctx, data):
    await ctx.async_send_service("switch", {"on": 0})


async def _control(ctx, data):
    percentage = data.get("percentage")
    preset = data.get("preset_mode")
    if preset is not None and preset not in _MODES:
        raise ValueError("Unsupported 2M5L mode")
    if percentage is not None:
        if (
            isinstance(percentage, bool)
            or not isinstance(percentage, int)
            or not 0 <= percentage <= 100
        ):
            raise ValueError("Percentage must be an integer in 0..100")
        if preset not in (None, "手动"):
            raise ValueError("A fixed speed requires manual mode")
        if percentage == 0:
            await _off(ctx, data)
            return
        preset = "手动"
    if _fan_state(ctx)["is_on"] is not True:
        await ctx.async_send_service("switch", {"on": 1})
    if preset is not None:
        await ctx.async_send_service("mode", {"mode": _MODES[preset]})
    if percentage is not None:
        await ctx.async_send_service("fan", {"gear": ceil(percentage / 25)})


def _reading(sid, field, key, name, maximum, *, labels=None, **metadata):
    def read(ctx):
        value = _number(ctx, sid, field, maximum)
        return {"native_value": labels.get(value) if labels is not None else value}

    return EntitySpec(
        platform="sensor", key=key, name=name, state=read, metadata=metadata
    )


def _problem(sid, field, key, name):
    def read(ctx):
        value = _number(ctx, sid, field, 1)
        return {"is_on": {0: False, 1: True}.get(value)}

    return EntitySpec(
        platform="binary_sensor",
        key=key,
        name=name,
        state=read,
        metadata={"device_class": "problem", "entity_category": "diagnostic"},
    )


class Purifier3iAdapter:
    prod_id = "2M5L"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        specs = []
        if all(context.has_service(sid) for sid in ("switch", "mode", "fan")):
            specs.append(
                EntitySpec(
                    platform="fan",
                    key="purifier",
                    name="净化器",
                    state=_fan_state,
                    metadata={
                        "preset_modes": tuple(_MODES),
                        "supports_percentage": True,
                        "percentage_step": 25,
                    },
                    actions={
                        "turn_on": _control,
                        "turn_off": _off,
                        "set_percentage": _control,
                        "set_preset_mode": _control,
                    },
                )
            )
        if context.has_service("pm25"):
            specs.append(
                _reading(
                    "pm25",
                    "current",
                    "pm25",
                    "PM2.5",
                    1000,
                    unit="µg/m³",
                    device_class="pm25",
                    state_class="measurement",
                )
            )
        if context.has_service("airQuality"):
            specs.append(
                _reading(
                    "airQuality", "level", "air_quality", "空气质量", 3, labels=_QUALITY
                )
            )
        if context.has_service("cav"):
            specs.append(
                _reading(
                    "cav",
                    "current",
                    "clean_air_volume",
                    "累计净化空气量",
                    99999999.9,
                    unit="m³",
                    state_class="total_increasing",
                )
            )
        if context.has_service("filterElement1"):
            specs.extend(
                (
                    _reading(
                        "filterElement1",
                        "leftPercentage",
                        "filter_life",
                        "滤芯寿命",
                        100,
                        unit="%",
                        state_class="measurement",
                        entity_category="diagnostic",
                    ),
                    _reading(
                        "filterElement1",
                        "leftTime",
                        "filter_hours",
                        "滤芯剩余时长",
                        9999,
                        unit="h",
                        device_class="duration",
                        entity_category="diagnostic",
                    ),
                    _problem("filterElement1", "alarm", "filter_alarm", "滤芯告警"),
                )
            )
        if context.has_service("faultDetection"):
            specs.extend(
                (
                    _problem("faultDetection", "status", "fault", "设备故障"),
                    _reading(
                        "faultDetection",
                        "code",
                        "fault_reason",
                        "故障信息",
                        102,
                        labels=_FAULTS,
                        entity_category="diagnostic",
                    ),
                )
            )
        return tuple(specs)


ADAPTER = Purifier3iAdapter()
