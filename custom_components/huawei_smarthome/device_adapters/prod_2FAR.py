"""Product adapter for Huawei 2FAR (MC3-Air 协议新风 / 成都美景舒适家).

Profile (2FAR.json, cached):

  switch.on            bool RW            总开关
  mode.mode            enum RW 0 自动 / 1 内循环 / 2 外循环 / 3 混风 /
                              4 夜间模式 / 5 假日模式 / 6 热交换 / 7 定时模式
  fan.gear             enum RW 0 自动 / 1 超低风 / 2 低风 / 3 中风 / 4 中高风 /
                              5 高风 / 6 强风 / 7 超强风
  fan.speed            int  RW 0..100 %   数值风速（capability.numericalFanSpeedSwitch
                                          未开启时云端不使用）
  temperature.current  int  R  ℃
  humidity.current     int  R  0..1000 %  实测按百分数上报
  humidity.target      int  RW 0..100 %
  pm25.current         int  R  μg/m³
  co2.current          int  R  ppm
  tvoc.current         int  R  μg/m³
  status.status        enum R 0 已关闭 / 1 运行中 / 2 休眠中
  filterElement1..8    滤芯寿命 / 告警 / 类型

For HomeKit the fan implements SET_SPEED: the 0..7 gear is projected onto
HomeKit's rotation-speed percentage (0 % = 自动, 100 % = 超强风) and the gear
labels are exposed as preset modes in Home Assistant.  Writing a percentage
snaps back to the nearest gear, because this product's numerical speed
characteristic is reported as disabled (``numericalFanSpeedSwitch = 000``).

Deliberately not exposed:

* ``dhSwitch`` — the Profile has no description for it and the bundle is not
  available offline; a guessed label would be worse than none.
* ``windSpeedEx`` (upper/lower outlet percentages) — not present in the live
  service map of this unit.
* per-filter sensors — this unit reports all eight filters as ``id=0`` /
  ``leftPer=0`` (unconfigured).  One aggregate "滤芯告警" + "最低滤芯寿命"
  is exposed instead of 16 empty entities; the aggregate lights up as soon as
  a filter is configured and alarms.
* ``controlStrategy`` / ``capability`` / ``queryAction`` / OTA.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_GEAR_LABELS = (
    "自动",
    "超低风",
    "低风",
    "中风",
    "中高风",
    "高风",
    "强风",
    "超强风",
)
_MODE_LABELS = (
    "自动",
    "内循环",
    "外循环",
    "混风",
    "夜间模式",
    "假日模式",
    "热交换",
    "定时模式",
)
_STATUS_LABELS = {0: "已关闭", 1: "运行中", 2: "休眠中"}
_FILTER_SIDS = tuple(f"filterElement{i}" for i in range(1, 9))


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


def _gear(device: DeviceContext) -> int | None:
    gear = _int(device.value("fan", "gear"))
    return gear if gear is not None and 0 <= gear <= 7 else None


def _percentage(device: DeviceContext) -> int | None:
    gear = _gear(device)
    if gear is None:
        return None
    return round(gear * 100 / 7)


def _label(values: tuple[str, ...], index: Any) -> str | None:
    number = _int(index)
    if number is None or not 0 <= number < len(values):
        return None
    return values[number]


async def _fan_turn_on(context: DeviceContext, data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 1})
    percentage = data.get("percentage")
    if percentage is not None:
        await _fan_set_percentage(context, {"percentage": percentage})
    preset = data.get("preset_mode")
    if preset is not None:
        await _fan_set_preset(context, {"preset_mode": preset})


async def _fan_turn_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 0})


async def _fan_set_percentage(
    context: DeviceContext,
    data: Mapping[str, Any],
) -> None:
    percentage = _number(data.get("percentage"))
    if percentage is None:
        raise ValueError("2FAR percentage is required")
    gear = round(min(max(percentage, 0.0), 100.0) * 7 / 100)
    await context.async_send_service("fan", {"gear": int(gear)})


async def _fan_set_preset(context: DeviceContext, data: Mapping[str, Any]) -> None:
    preset = data.get("preset_mode")
    if preset not in _GEAR_LABELS:
        raise ValueError(f"2FAR unsupported fan preset: {preset!r}")
    await context.async_send_service("fan", {"gear": _GEAR_LABELS.index(preset)})


def _fan_entity(context: DeviceContext, profile: Mapping[str, Any]) -> EntitySpec | None:
    if not context.has_service("switch") or _field(profile, "switch", "on") is None:
        return None
    if not context.has_service("fan") or _field(profile, "fan", "gear") is None:
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        return {
            "is_on": _bool(device.value("switch", "on")),
            "percentage": _percentage(device),
            "preset_mode": _label(_GEAR_LABELS, device.value("fan", "gear")),
        }

    return EntitySpec(
        platform="fan",
        key="fan",
        name="新风",
        state=state,
        metadata={
            "supports_percentage": True,
            "percentage_step": 1,
            "preset_modes": list(_GEAR_LABELS),
        },
        actions={
            "turn_on": _fan_turn_on,
            "turn_off": _fan_turn_off,
            "set_percentage": _fan_set_percentage,
            "set_preset_mode": _fan_set_preset,
        },
    )


async def _select_mode(context: DeviceContext, data: Mapping[str, Any]) -> None:
    option = data.get("option")
    if option not in _MODE_LABELS:
        raise ValueError(f"2FAR unsupported mode: {option!r}")
    await context.async_send_service("mode", {"mode": _MODE_LABELS.index(option)})


def _mode_entity(context: DeviceContext, profile: Mapping[str, Any]) -> EntitySpec | None:
    if not context.has_service("mode") or _field(profile, "mode", "mode") is None:
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        return {
            "current_option": _label(_MODE_LABELS, device.value("mode", "mode"))
        }

    return EntitySpec(
        platform="select",
        key="mode",
        name="运行模式",
        state=state,
        metadata={"options": list(_MODE_LABELS)},
        actions={"select_option": _select_mode},
    )


def _sensor(
    context: DeviceContext,
    profile: Mapping[str, Any],
    sid: str,
    field: str,
    key: str,
    name: str,
    *,
    unit: str | None = None,
    device_class: str | None = None,
    state_class: str | None = None,
    scale: float = 1.0,
) -> EntitySpec | None:
    if not context.has_service(sid) or _field(profile, sid, field) is None:
        return None

    metadata: dict[str, Any] = {}
    if unit is not None:
        metadata["unit"] = unit
    if device_class is not None:
        metadata["device_class"] = device_class
    if state_class is not None:
        metadata["state_class"] = state_class

    def state(device: DeviceContext) -> Mapping[str, Any]:
        value = _number(device.value(sid, field))
        return {"native_value": None if value is None else round(value / scale, 2)}

    return EntitySpec(
        platform="sensor",
        key=key,
        name=name,
        state=state,
        metadata=metadata,
    )


def _status_entity(context: DeviceContext, profile: Mapping[str, Any]) -> EntitySpec | None:
    if not context.has_service("status") or _field(profile, "status", "status") is None:
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        return {
            "native_value": _STATUS_LABELS.get(_int(device.value("status", "status")))
        }

    return EntitySpec(
        platform="sensor",
        key="status",
        name="运行状态",
        state=state,
        metadata={"entity_category": "diagnostic"},
    )


def _filter_alarm(context: DeviceContext, profile: Mapping[str, Any]) -> EntitySpec | None:
    if not any(_field(profile, sid, "alarm") is not None for sid in _FILTER_SIDS):
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        alarms = [
            _int(device.value(sid, "alarm"))
            for sid in _FILTER_SIDS
            if device.value(sid, "alarm") is not None
        ]
        known = [value for value in alarms if value is not None]
        return {"is_on": None if not known else any(value == 1 for value in known)}

    return EntitySpec(
        platform="binary_sensor",
        key="filter_alarm",
        name="滤芯告警",
        state=state,
        metadata={"device_class": "problem"},
    )


def _filter_life(context: DeviceContext, profile: Mapping[str, Any]) -> EntitySpec | None:
    if not any(_field(profile, sid, "leftPer") is not None for sid in _FILTER_SIDS):
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        values = [
            _number(device.value(sid, "leftPer"))
            for sid in _FILTER_SIDS
            if device.value(sid, "leftPer") is not None
        ]
        configured = [value for value in values if value is not None and value > 0]
        return {"native_value": min(configured) if configured else None}

    return EntitySpec(
        platform="sensor",
        key="filter_life",
        name="滤芯剩余寿命",
        state=state,
        metadata={
            "unit": "%",
            "state_class": "measurement",
            "entity_category": "diagnostic",
        },
    )


class Product2FARAdapter:
    """MC3-Air 协议新风 (2FAR)."""

    prod_id = "2FAR"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        profile = context.profile
        if profile is None:
            return ()

        entities: list[EntitySpec] = []
        for factory in (
            _fan_entity,
            _mode_entity,
            _status_entity,
            _filter_alarm,
            _filter_life,
        ):
            spec = factory(context, profile)
            if spec is not None:
                entities.append(spec)

        for spec in (
            _sensor(
                context,
                profile,
                "pm25",
                "current",
                "pm25",
                "PM2.5",
                unit="µg/m³",
                state_class="measurement",
            ),
            _sensor(
                context,
                profile,
                "co2",
                "current",
                "co2",
                "CO2",
                unit="ppm",
                state_class="measurement",
            ),
            _sensor(
                context,
                profile,
                "tvoc",
                "current",
                "tvoc",
                "TVOC",
                unit="µg/m³",
                state_class="measurement",
            ),
            _sensor(
                context,
                profile,
                "temperature",
                "current",
                "temperature",
                "温度",
                unit="°C",
                device_class="temperature",
                state_class="measurement",
            ),
            _sensor(
                context,
                profile,
                "humidity",
                "current",
                "humidity",
                "湿度",
                unit="%",
                device_class="humidity",
                state_class="measurement",
            ),
        ):
            if spec is not None:
                entities.append(spec)

        # 目标湿度：0 表示未设置，原样保留（HA 显示 0 %）。
        if context.has_service("humidity") and _field(
            profile, "humidity", "target"
        ) is not None:

            async def set_humidity(
                ctx: DeviceContext, data: Mapping[str, Any]
            ) -> None:
                value = _number(data.get("value"))
                if value is None:
                    raise ValueError("2FAR humidity target is required")
                await ctx.async_send_service(
                    "humidity", {"target": round(min(max(value, 0.0), 100.0))}
                )

            entities.append(
                EntitySpec(
                    platform="number",
                    key="humidity_target",
                    name="目标湿度",
                    state=lambda ctx: {
                        "native_value": _number(ctx.value("humidity", "target"))
                    },
                    metadata={
                        "min": 0,
                        "max": 100,
                        "step": 1,
                        "unit": "%",
                        "entity_category": "config",
                    },
                    actions={"set_value": set_humidity},
                )
            )

        return tuple(entities)


ADAPTER = Product2FARAdapter()