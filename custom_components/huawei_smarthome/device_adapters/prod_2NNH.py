"""User-contributed protocol for Huawei product 2NNH (B39AC 中央空调温控器).

设备信息（实测）:
  型号 B39AC / 厂商 青岛中弘数字 / 设备类型 中央空调温控器
  prodId 2NNH

可用服务（来自设备 Profile）:
  switch.on             bool   RW  1=开 0=关
  mode.mode             enum   RW  1=自动 2=制冷 3=制热 4=通风 5=除湿
                                  6=干燥 7=睡眠 8=清爽 9=换气 10=预热
                                  11=地暖+制热 12=地暖 … 21=除湿再热
  fan.gear              enum   RW  0=自动 1=超低风 2=低风 3=中风 4=中高风
                                  5=高风 6=强风 7=超强风 9=静音 10=中低风 11=超高风
  fan.speed             int    RW  0-100 %
  temperature.target    float  RW  16.0-35.0 ℃（步长 1）
  temperature.current   float  R   室温 ℃
  humidity.current      int    R   室内湿度 %
  faultDetection.code   int    R   故障码，0 表示正常
  faultDetection.status int    R   故障标志

对外实体:
  climate.air_conditioner  开关 / 模式 / 目标温度 / 风速 + 当前室温
  sensor.room_temperature  室内温度
  sensor.indoor_humidity   室内湿度（设备上报时）
  binary_sensor.problem    故障标志（附 fault_code / fault_description 属性）

说明:
  - 设备支持 21 种模式，但 Home Assistant climate 只能表达
    auto/cool/heat/fan_only/dry，其余模式只做状态回读（hvac_mode 报 unknown），
    不会被适配器下发。
  - 目标温度 16-35 ℃，步长 1 ℃（Profile 中 showZeroFiveStep=false）。
  - 风速用 gear 枚举映射到 climate 的 fan_mode；fan.speed（0-100 连续值）未单独暴露。
  - 上下/左右风向（fan.verticalDirection / horizontalDirection）暂未映射为 swing_mode。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_TEMP_MIN = 16.0
_TEMP_MAX = 35.0

_SWITCH_SID = "switch"
_SWITCH_FIELD = "on"
_MODE_SID = "mode"
_MODE_FIELD = "mode"
_TEMP_SID = "temperature"
_FAN_SID = "fan"
_HUMIDITY_SID = "humidity"
_FAULT_SID = "faultDetection"

# 设备模式 -> HA hvac_mode。
# 1-5 是可双向控制的规范模式；6-21 只在回读时归类，避免 hvac_mode 落到 "off"
# 造成"明明是睡眠/地暖，HA 显示关机"的误导（不会被下发）。
_DEV_TO_HVAC = {
    1: "auto",       # 自动
    2: "cool",       # 制冷
    3: "heat",       # 制热
    4: "fan_only",   # 通风
    5: "dry",        # 除湿
    6: "dry",        # 干燥
    7: "auto",       # 睡眠（仅回读）
    8: "fan_only",   # 清爽
    9: "fan_only",   # 换气
    10: "heat",      # 预热
    11: "heat",      # 地暖+制热
    12: "heat",      # 地暖
    13: "auto",      # 自动制热
    14: "auto",      # 自动制冷
    15: "dry",       # 等温除湿
    16: "cool",      # 地冷
    17: "cool",      # 地冷+制冷
    18: "dry",       # 自动除湿
    19: "dry",       # 个性除湿
    20: "dry",       # 舒适除湿
    21: "dry",       # 除湿再热
}
# 只有这 5 个规范模式会被下发
_HVAC_TO_DEV = {1: "auto", 2: "cool", 3: "heat", 4: "fan_only", 5: "dry"}
_HVAC_TO_DEV = {value: key for key, value in _HVAC_TO_DEV.items()}
_HVAC_MODES = ["off", "auto", "cool", "heat", "fan_only", "dry"]

# fan.gear -> HA fan_mode（缺省表，实际以设备 Profile 的枚举为准）
_GEAR_LABELS = {
    0: "auto",
    1: "ultralow",
    2: "low",
    3: "medium",
    4: "medium_high",
    5: "high",
    6: "strong",
    7: "turbo",
    9: "mute",
    10: "medium_low",
    11: "super_high",
}
_LABEL_TO_GEAR = {label: gear for gear, label in _GEAR_LABELS.items()}


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None if value is None else int(value)
    if isinstance(value, str):
        try:
            return int(round(float(value.strip())))
        except (TypeError, ValueError):
            return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _profile_service(context: DeviceContext, sid: str) -> Mapping[str, Any] | None:
    if not isinstance(context.profile, Mapping):
        return None
    services = context.profile.get("services")
    if not isinstance(services, list):
        return None
    for service in services:
        if isinstance(service, Mapping) and service.get("serviceId") == sid:
            return service
    return None


def _enum_labels(context: DeviceContext, sid: str, field: str) -> dict[int, str]:
    """Return {enumVal: enumList index} for one characteristic (values kept local)."""
    service = _profile_service(context, sid)
    if not service:
        return {}
    for characteristic in service.get("characteristics", ()):
        if characteristic.get("characteristicName") != field:
            continue
        labels: dict[int, str] = {}
        for item in characteristic.get("enumList", ()):
            value = _as_int(item.get("enumVal"))
            if value is not None:
                # 优先中文标签（HA 界面就是中文），没有再用英文/枚举值
                labels[value] = str(item.get("descCh") or item.get("descEn") or value)
        return labels
    return {}


def _gear_labels(context: DeviceContext) -> dict[str, int]:
    """Sorted supported gear list for the climate entity's fan_modes."""
    available = _enum_labels(context, _FAN_SID, "gear")
    gears = {
        _GEAR_LABELS[value]: value
        for value in sorted(_GEAR_LABELS)
        if not available or value in available
    }
    return gears or dict(_LABEL_TO_GEAR)


async def _turn_on(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service(_SWITCH_SID, {_SWITCH_FIELD: 1})


async def _turn_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service(_SWITCH_SID, {_SWITCH_FIELD: 0})


async def _set_hvac_mode(context: DeviceContext, data: Mapping[str, Any]) -> None:
    hvac_mode = str(data.get("hvac_mode") or "")
    if hvac_mode == "off":
        await context.async_send_service(_SWITCH_SID, {_SWITCH_FIELD: 0})
        return
    device_mode = _HVAC_TO_DEV.get(hvac_mode)
    if device_mode is None:
        raise ValueError(f"unsupported hvac_mode: {hvac_mode}")
    powered_on = _as_int(context.value(_SWITCH_SID, _SWITCH_FIELD)) == 1
    await context.async_send_service(_MODE_SID, {_MODE_FIELD: device_mode})
    if not powered_on:
        await context.async_send_service(_SWITCH_SID, {_SWITCH_FIELD: 1})


async def _set_temperature(context: DeviceContext, data: Mapping[str, Any]) -> None:
    temperature = _as_float(data.get("temperature"))
    if temperature is None:
        return
    target = max(_TEMP_MIN, min(_TEMP_MAX, round(temperature)))
    await context.async_send_service(_TEMP_SID, {"target": target})


async def _set_fan_mode(context: DeviceContext, data: Mapping[str, Any]) -> None:
    fan_mode = str(data.get("fan_mode") or "")
    gear = _gear_labels(context).get(fan_mode)
    if gear is None:
        raise ValueError(f"unsupported fan_mode: {fan_mode}")
    await context.async_send_service(_FAN_SID, {"gear": gear})


class Product2NNHAdapter:
    """2NNH（B39AC 中央空调温控器）适配器。"""

    prod_id = "2NNH"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        if context.profile is None:
            return ()

        entities: list[EntitySpec] = []
        gears = _gear_labels(context)

        # --- climate: 开关 / 模式 / 目标温度 / 风速 ------------------
        if context.has_service(_MODE_SID) and context.has_service(_TEMP_SID):
            labels = _enum_labels(context, _MODE_SID, _MODE_FIELD)
            hvac_modes = ["off"] + [
                hvac
                for hvac in _HVAC_MODES[1:]
                if not labels or _HVAC_TO_DEV[hvac] in labels
            ]

            def climate_state(device: DeviceContext) -> Mapping[str, Any]:
                power = _as_int(device.value(_SWITCH_SID, _SWITCH_FIELD))
                mode = _as_int(device.value(_MODE_SID, _MODE_FIELD))
                if power == 0:
                    hvac_mode: str | None = "off"
                elif mode is None:
                    hvac_mode = None
                else:
                    # 设备处于 HA 表达不了的模式（睡眠/地暖/干燥…）时不猜测
                    hvac_mode = _DEV_TO_HVAC.get(mode)

                if hvac_mode == "off":
                    action = "off"
                elif hvac_mode == "cool":
                    action = "cooling"
                elif hvac_mode == "heat":
                    action = "heating"
                elif hvac_mode == "dry":
                    action = "drying"
                elif hvac_mode == "fan_only":
                    action = "fan"
                elif hvac_mode == "auto":
                    action = "idle"
                else:
                    action = None

                gear = _as_int(device.value(_FAN_SID, "gear"))
                target = _as_float(device.value(_TEMP_SID, "target"))
                if target is None:
                    target = _as_float(device.value(_TEMP_SID, "targetFloat"))

                return {
                    "hvac_mode": hvac_mode,
                    "hvac_action": action,
                    "current_temperature": _as_float(
                        device.value(_TEMP_SID, "current")
                    ),
                    "target_temperature": target,
                    "fan_mode": _GEAR_LABELS.get(gear) if gear is not None else None,
                }

            actions: dict[str, Any] = {
                "turn_on": _turn_on,
                "turn_off": _turn_off,
                "set_hvac_mode": _set_hvac_mode,
                "set_temperature": _set_temperature,
            }
            if gears:
                actions["set_fan_mode"] = _set_fan_mode

            entities.append(
                EntitySpec(
                    platform="climate",
                    key="air_conditioner",
                    name="温控",
                    state=climate_state,
                    metadata={
                        "hvac_modes": hvac_modes,
                        "fan_modes": list(gears),
                        "min_temp": _TEMP_MIN,
                        "max_temp": _TEMP_MAX,
                    },
                    actions=actions,
                )
            )

        # --- 室温传感器 ----------------------------------------------
        if context.has_service(_TEMP_SID):
            def temperature_state(device: DeviceContext) -> Mapping[str, Any]:
                return {"native_value": _as_float(device.value(_TEMP_SID, "current"))}

            entities.append(
                EntitySpec(
                    platform="sensor",
                    key="room_temperature",
                    name="室内温度",
                    state=temperature_state,
                    metadata={
                        "unit": "°C",
                        "device_class": "temperature",
                        "state_class": "measurement",
                    },
                )
            )

        # --- 湿度档位传感器 ------------------------------------------
        # 设备只上报 level（1=干燥 3=舒适 4=潮湿），不上报 current 百分比，
        # 所以这里暴露档位而不是一个永远 unknown 的湿度百分比实体。
        if context.has_service(_HUMIDITY_SID):
            humidity_labels = _enum_labels(context, _HUMIDITY_SID, "level")

            def humidity_state(device: DeviceContext) -> Mapping[str, Any]:
                level = _as_int(device.value(_HUMIDITY_SID, "level"))
                if level is None:
                    return {"native_value": None}
                return {"native_value": humidity_labels.get(level, level)}

            entities.append(
                EntitySpec(
                    platform="sensor",
                    key="humidity_level",
                    name="湿度档位",
                    state=humidity_state,
                    metadata={"icon": "mdi:water-percent"},
                )
            )

        # --- 故障 ----------------------------------------------------
        if context.has_service(_FAULT_SID):
            codes = _enum_labels(context, _FAULT_SID, "code")

            def problem_state(device: DeviceContext) -> Mapping[str, Any]:
                status = _as_int(device.value(_FAULT_SID, "status"))
                code = _as_int(device.value(_FAULT_SID, "code"))
                is_on = bool(status) if status is not None else bool(code)
                attributes: dict[str, Any] = {}
                if code is not None:
                    attributes["fault_code"] = code
                    if code and code in codes:
                        attributes["fault_description"] = codes[code]
                return {"is_on": is_on, "extra_state_attributes": attributes or None}

            entities.append(
                EntitySpec(
                    platform="binary_sensor",
                    key="problem",
                    name="故障",
                    state=problem_state,
                    metadata={"device_class": "problem"},
                )
            )

        return tuple(entities)


ADAPTER = Product2NNHAdapter()
