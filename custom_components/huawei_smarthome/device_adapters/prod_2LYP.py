"""Product adapter for Huawei 2LYP (720 智能空气净化器 3 Pro).

设备: 720 智能空气净化器 3 Pro（KJ820F-S820，柒贰零，deviceTypeId 013 空气净化器）

本型号此前没有适配器。Profile 与真机上报的服务一致（2026-12-12 快照）：

    switch.on                  bool RW  电源开关                     -> fan on/off
    mode.mode                  enum RW  0=手动 1=自动 2=睡眠 100=节能 -> fan preset_mode
    fan.gear                   enum RW  0=自动 1~6 档                -> fan percentage / 风速预设
    childLockSwitch.on         bool RW  童锁                         -> switch 童锁
    UVSwitch.on                bool RW  除菌(紫外线)                 -> switch 除菌
    monitoringSwitch.on        bool RW  待机监测                     -> switch 待机监测
    userFunctions.plasmaSwitch bool RW  等离子(需带上同服务其它字段)  -> switch 等离子
    faultDetection.code/status enum R   故障码                       -> binary_sensor 故障
    pm25.current               int  R   0~1000 μg/m³                 -> sensor 室内 PM2.5
    hcho.current               int  R   0~10000 μg/m³                -> sensor 甲醛
    voc.current                int  R   TVOC                         -> sensor TVOC
    allergen.current           int  R   过敏源                       -> sensor 过敏源
    humidity.current           int  R   0~100 %                      -> sensor 湿度
    userInformations.temperature float R ℃                          -> sensor 温度
    airQuality.level           enum R   0未知 1优 2良 3差 4差         -> sensor 空气质量
    cav.current                float R  m³（累计洁净空气量）          -> sensor（累计）
    weight.weight              int  R   μg（累计洁净颗粒物）          -> sensor（累计）
    city.outdoorPm25           int  R   室外 PM2.5                    -> sensor（诊断）
    filterElement1.leftPercentage int R 0~100 % 左侧滤芯余量           -> sensor
    filterElement1.leftTime    int  R   剩余小时                      -> sensor（诊断）
    filterElement2.*           同上                                   -> 右侧滤芯
    filterElement1/2.alarm     bool R   滤芯告警                      -> binary_sensor 滤芯告警

未映射:
    update.* / netInfo.* / timer / delay / timeZone / stbyMonitor /
    userFunctions.screenSwitch|keytoneSwitch|preMode|timerParaValue
        —— OTA/网络/定时/屏幕与按键设置，语义未标定或无用户价值，不建实体。

写入注意:
    * 所有 enumVal 在 Profile 里是字符串，真机只接受数值，统一 _coerce 数值化。
    * 风速与模式的关系：gear=0 表示"自动风"；选择具体档位前先下发 mode=0（手动），
      否则部分固件会忽略挡位写入。这是本机型与 2K8A 的差异之一。
    * 等离子开关在 userFunctions 服务里，同服务还有 screenSwitch/keytoneSwitch/
      preMode 等字段；写入时把当前值一起回传，避免云端把其它字段重置。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_MODE_LABELS = {0: "手动", 1: "自动", 2: "睡眠", 100: "节能"}
_MODE_BY_LABEL = {label: raw for raw, label in _MODE_LABELS.items()}

_GEAR_LABELS = {0: "自动", 1: "1档", 2: "2档", 3: "3档", 4: "4档", 5: "5档", 6: "6档"}
_GEAR_COUNT = 6
_GEAR_STEP = 100 / _GEAR_COUNT

_AIR_QUALITY_LABELS = {0: "未知", 1: "优", 2: "良", 3: "差", 4: "差"}

_FILTER_FAULT_LABELS = {
    0: "正常",
    100: "左侧滤网仓门盖已打开",
    101: "左侧滤网即将耗尽，请更换",
    102: "左侧滤网已耗尽，请更换",
    103: "左侧滤网外包装袋未拆除",
    104: "左侧未检测到原厂滤网",
    200: "右侧滤网仓门盖已打开",
    201: "右侧滤网即将耗尽，请更换",
    202: "右侧滤网已耗尽，请更换",
    203: "右侧滤网外包装袋未拆除",
    204: "右侧未检测到原厂滤网",
    210: "两侧滤网仓门盖已打开",
}

_GENERIC_FAULT_LABELS = {0: "正常", 1: "设备运行异常"}


# ---------------------------------------------------------------------
# 取值 / Profile 工具
# ---------------------------------------------------------------------
def _int(value: Any) -> int | None:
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


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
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


def _field(context: DeviceContext, sid: str, name: str) -> Mapping[str, Any] | None:
    profile = context.profile
    if not isinstance(profile, Mapping):
        return None
    services = profile.get("services")
    if not isinstance(services, list):
        return None
    for service in services:
        if not isinstance(service, Mapping) or service.get("serviceId") != sid:
            continue
        for item in service.get("characteristics", ()):
            if isinstance(item, Mapping) and item.get("characteristicName") == name:
                return item
    return None


def _is_writable(field: Mapping[str, Any] | None) -> bool:
    if not field:
        return True
    return "W" in str(field.get("method") or "RW").upper()


def _coerce(value: Any, field: Mapping[str, Any] | None) -> Any:
    """Encode a command value using the Profile characteristic type."""
    if not isinstance(field, Mapping):
        return value
    data_type = str(field.get("characteristicType") or "").casefold()
    if data_type in {"bool", "int", "integer", "enum"}:
        number = _number(value)
        if number is None:
            return value
        return int(number) if number.is_integer() else number
    return value


def _enum_value(field: Mapping[str, Any] | None, wanted: Any, fallback: Any) -> Any:
    raw: Any = fallback
    if isinstance(field, Mapping):
        for option in field.get("enumList", ()):
            if not isinstance(option, Mapping):
                continue
            candidate = option.get("enumVal")
            if candidate is not None and str(candidate) == str(wanted):
                raw = candidate
                break
    return _coerce(raw, field)


def _percentage_from_gear(gear: Any) -> int | None:
    value = _int(gear)
    if value is None or value <= 0:
        # gear=0 表示自动风，没有固定百分比
        return None
    value = min(value, _GEAR_COUNT)
    return int(round(value * _GEAR_STEP))


def _gear_from_percentage(percentage: Any) -> int | None:
    number = _number(percentage)
    if number is None:
        return None
    number = min(max(number, 1.0), 100.0)
    return int(min(max(round(number / _GEAR_STEP), 1), _GEAR_COUNT))


# ---------------------------------------------------------------------
# 实体构造
# ---------------------------------------------------------------------
def _make_switch(context: DeviceContext, sid: str, field_name: str, key: str, name: str) -> EntitySpec:
    field = _field(context, sid, field_name)
    on_value = _enum_value(field, 1, 1)
    off_value = _enum_value(field, 0, 0)

    async def turn_on(device: DeviceContext, _data: Mapping[str, Any]) -> None:
        await device.async_send_service(sid, {field_name: on_value})

    async def turn_off(device: DeviceContext, _data: Mapping[str, Any]) -> None:
        await device.async_send_service(sid, {field_name: off_value})

    return EntitySpec(
        platform="switch",
        key=key,
        name=name,
        state=lambda device: {"is_on": _bool(device.value(sid, field_name))},
        actions={"turn_on": turn_on, "turn_off": turn_off},
    )


def _make_sensor(
    sid: str,
    field_name: str,
    key: str,
    name: str,
    *,
    unit: str | None = None,
    device_class: str | None = None,
    state_class: str | None = None,
    entity_category: str | None = None,
    icon: str | None = None,
    decode: Any = None,
) -> EntitySpec:
    decoder = decode or (lambda value: _number(value))

    def state(device: DeviceContext) -> Mapping[str, Any]:
        return {"native_value": decoder(device.value(sid, field_name))}

    metadata: dict[str, Any] = {}
    if unit is not None:
        metadata["unit"] = unit
    if device_class is not None:
        metadata["device_class"] = device_class
    if state_class is not None:
        metadata["state_class"] = state_class
    if entity_category is not None:
        metadata["entity_category"] = entity_category
    if icon is not None:
        metadata["icon"] = icon

    return EntitySpec(
        platform="sensor", key=key, name=name, state=state, metadata=metadata
    )


def _make_binary(key: str, name: str, read, device_class: str | None = None) -> EntitySpec:
    def state(device: DeviceContext) -> Mapping[str, Any]:
        return {"is_on": read(device)}

    return EntitySpec(
        platform="binary_sensor",
        key=key,
        name=name,
        state=state,
        metadata={"device_class": device_class} if device_class else {},
    )


class Product2LYPAdapter:
    """720 智能空气净化器 3 Pro (2LYP) 的实体定义。"""

    prod_id = "2LYP"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        profile = context.profile
        if profile is None:
            return ()

        entities: list[EntitySpec] = []

        # --- fan：电源 / 模式 / 风速 --------------------------------
        if context.has_service("switch"):
            power_field = _field(context, "switch", "on")
            mode_field = _field(context, "mode", "mode")
            gear_field = _field(context, "fan", "gear")
            on_value = _enum_value(power_field, 1, 1)
            off_value = _enum_value(power_field, 0, 0)

            mode_presets = tuple(
                label for raw, label in _MODE_LABELS.items()
            )
            gear_presets = tuple(f"风速:{label}" for label in _GEAR_LABELS.values())
            presets = mode_presets + gear_presets

            def fan_state(device: DeviceContext) -> Mapping[str, Any]:
                raw_mode = _int(device.value("mode", "mode"))
                return {
                    "is_on": _bool(device.value("switch", "on")),
                    "percentage": _percentage_from_gear(device.value("fan", "gear")),
                    "preset_mode": _MODE_LABELS.get(raw_mode) if raw_mode is not None else None,
                }

            async def _apply_preset(device: DeviceContext, preset: Any) -> None:
                wanted = str(preset)
                if wanted in _MODE_BY_LABEL:
                    raw = _MODE_BY_LABEL[wanted]
                    await device.async_send_service(
                        "mode", {"mode": _enum_value(mode_field, raw, raw)}
                    )
                    return
                for gear, label in _GEAR_LABELS.items():
                    if wanted == f"风速:{label}":
                        if gear > 0:
                            # 先切手动，否则自动/睡眠模式下挡位会被忽略
                            await device.async_send_service("mode", {"mode": _enum_value(mode_field, 0, 0)})
                        await device.async_send_service(
                            "fan", {"gear": _enum_value(gear_field, gear, gear)}
                        )
                        return
                raise ValueError(f"unsupported preset_mode: {wanted}")

            async def turn_on(device: DeviceContext, data: Mapping[str, Any]) -> None:
                await device.async_send_service("switch", {"on": on_value})
                preset = data.get("preset_mode")
                percentage = data.get("percentage")
                if preset is not None:
                    await _apply_preset(device, preset)
                elif percentage is not None:
                    gear = _gear_from_percentage(percentage)
                    await device.async_send_service("mode", {"mode": _enum_value(mode_field, 0, 0)})
                    await device.async_send_service("fan", {"gear": _enum_value(gear_field, gear, gear)})

            async def turn_off(device: DeviceContext, _data: Mapping[str, Any]) -> None:
                await device.async_send_service("switch", {"on": off_value})

            async def set_percentage(device: DeviceContext, data: Mapping[str, Any]) -> None:
                gear = _gear_from_percentage(data.get("percentage"))
                if gear is None:
                    return
                await device.async_send_service("mode", {"mode": _enum_value(mode_field, 0, 0)})
                await device.async_send_service("fan", {"gear": _enum_value(gear_field, gear, gear)})

            async def set_preset_mode(device: DeviceContext, data: Mapping[str, Any]) -> None:
                await _apply_preset(device, data.get("preset_mode"))

            entities.append(
                EntitySpec(
                    platform="fan",
                    key="purifier",
                    name="净化器",
                    state=fan_state,
                    metadata={
                        "supports_percentage": True,
                        "percentage_step": _GEAR_STEP,
                        "preset_modes": list(presets),
                    },
                    actions={
                        "turn_on": turn_on,
                        "turn_off": turn_off,
                        "set_percentage": set_percentage,
                        "set_preset_mode": set_preset_mode,
                    },
                )
            )

        # --- 布尔开关 ------------------------------------------------
        for sid, field_name, key, name in (
            ("childLockSwitch", "on", "child_lock", "童锁"),
            ("UVSwitch", "on", "uv", "除菌（紫外线）"),
            ("monitoringSwitch", "on", "monitoring", "待机监测"),
        ):
            if context.has_service(sid) and _is_writable(_field(context, sid, field_name)):
                entities.append(_make_switch(context, sid, field_name, key, name))

        # --- 等离子：userFunctions 是复合服务，写入时回填其它字段 ---
        if context.has_service("userFunctions"):
            plasma_field = _field(context, "userFunctions", "plasmaSwitch")
            if _is_writable(plasma_field):
                async def _set_plasma(device: DeviceContext, is_on: bool) -> None:
                    current = device.service_state("userFunctions")
                    payload: dict[str, Any] = {
                        key: current[key]
                        for key in ("preMode", "screenSwitch", "keytoneSwitch", "timerParaValue")
                        if current.get(key) is not None
                    }
                    payload["plasmaSwitch"] = _enum_value(plasma_field, 1 if is_on else 0, 1)
                    await device.async_send_service("userFunctions", payload)

                async def plasma_on(device: DeviceContext, _data: Mapping[str, Any]) -> None:
                    await _set_plasma(device, True)

                async def plasma_off(device: DeviceContext, _data: Mapping[str, Any]) -> None:
                    await _set_plasma(device, False)

                entities.append(
                    EntitySpec(
                        platform="switch",
                        key="plasma",
                        name="等离子",
                        state=lambda device: {
                            "is_on": _bool(device.value("userFunctions", "plasmaSwitch"))
                        },
                        actions={"turn_on": plasma_on, "turn_off": plasma_off},
                    )
                )

        # --- 环境传感器 ----------------------------------------------
        if context.has_service("pm25"):
            entities.append(
                _make_sensor(
                    "pm25", "current", "pm25", "室内 PM2.5",
                    unit="µg/m³", device_class="pm25",
                    state_class="measurement", decode=_int,
                )
            )
        if context.has_service("hcho"):
            entities.append(
                _make_sensor(
                    "hcho", "current", "hcho", "甲醛",
                    unit="µg/m³", state_class="measurement",
                    icon="mdi:chemical-weapon", decode=_int,
                )
            )
        if context.has_service("voc"):
            entities.append(
                _make_sensor(
                    "voc", "current", "voc", "TVOC",
                    unit="µg/m³", state_class="measurement",
                    icon="mdi:air-filter", decode=_int,
                )
            )
        if context.has_service("allergen"):
            entities.append(
                _make_sensor(
                    "allergen", "current", "allergen", "过敏源",
                    unit="µg/m³", state_class="measurement",
                    icon="mdi:flower-pollen", decode=_int,
                )
            )
        if context.has_service("humidity"):
            entities.append(
                _make_sensor(
                    "humidity", "current", "humidity", "湿度",
                    unit="%", device_class="humidity",
                    state_class="measurement", decode=_int,
                )
            )
        if context.has_service("userInformations"):
            entities.append(
                _make_sensor(
                    "userInformations", "temperature", "temperature", "温度",
                    unit="°C", device_class="temperature",
                    state_class="measurement", decode=_number,
                )
            )
        if context.has_service("airQuality"):
            quality_labels = {
                _int(option.get("enumVal")): str(option.get("descCh") or "")
                for option in (_field(context, "airQuality", "level") or {}).get("enumList", ())
            }

            def quality_state(device: DeviceContext) -> Mapping[str, Any]:
                raw = _int(device.value("airQuality", "level"))
                if raw is None:
                    return {"native_value": None}
                return {"native_value": quality_labels.get(raw, raw)}

            entities.append(
                EntitySpec(
                    platform="sensor",
                    key="air_quality",
                    name="空气质量",
                    state=quality_state,
                    metadata={"icon": "mdi:air-filter"},
                )
            )
        if context.has_service("cav"):
            entities.append(
                _make_sensor(
                    "cav", "current", "clean_air_volume", "累计洁净空气量",
                    unit="m³", state_class="total_increasing",
                    icon="mdi:weather-windy", decode=_number,
                )
            )
        if context.has_service("weight"):
            entities.append(
                _make_sensor(
                    "weight", "weight", "clean_weight", "累计洁净颗粒物",
                    unit="µg", state_class="total_increasing",
                    icon="mdi:weight", decode=_int,
                )
            )
        if context.has_service("city"):
            entities.append(
                _make_sensor(
                    "city", "outdoorPm25", "outdoor_pm25", "室外 PM2.5",
                    unit="µg/m³", state_class="measurement",
                    entity_category="diagnostic", decode=_int,
                )
            )

        # --- 滤芯 ----------------------------------------------------
        for index in (1, 2):
            sid = f"filterElement{index}"
            if not context.has_service(sid):
                continue
            side = "左侧" if index == 1 else "右侧"
            entities.append(
                _make_sensor(
                    sid, "leftPercentage", f"filter{index}_left",
                    f"{side}滤芯余量",
                    unit="%", state_class="measurement",
                    icon="mdi:air-filter", decode=_int,
                )
            )
            entities.append(
                _make_sensor(
                    sid, "leftTime", f"filter{index}_time",
                    f"{side}滤芯剩余时间",
                    unit="h", entity_category="diagnostic",
                    icon="mdi:timer-sand", decode=_int,
                )
            )

        if context.has_service("filterElement1") or context.has_service("filterElement2"):
            def filter_alarm(device: DeviceContext) -> bool | None:
                alarms = [
                    _bool(device.value(f"filterElement{i}", "alarm"))
                    for i in (1, 2)
                    if device.has_service(f"filterElement{i}")
                ]
                alarms = [a for a in alarms if a is not None]
                return any(alarms) if alarms else None

            entities.append(
                _make_binary(
                    "filter_alarm", "滤芯告警", filter_alarm, "problem"
                )
            )

        # --- 故障 ----------------------------------------------------
        if context.has_service("faultDetection"):
            code_labels = {
                _int(option.get("enumVal")): str(option.get("descCh") or "")
                for option in (_field(context, "faultDetection", "code") or {}).get("enumList", ())
            } or _FILTER_FAULT_LABELS
            status_labels = _GENERIC_FAULT_LABELS

            def problem_state(device: DeviceContext) -> Mapping[str, Any]:
                status = _int(device.value("faultDetection", "status"))
                code = _int(device.value("faultDetection", "code"))
                is_on = bool(status) if status is not None else bool(code)
                attributes: dict[str, Any] = {}
                if code is not None:
                    attributes["fault_code"] = code
                    if code and code in code_labels:
                        attributes["fault_description"] = code_labels[code]
                if status is not None and status in status_labels:
                    attributes["fault_status"] = status_labels[status]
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


ADAPTER = Product2LYPAdapter()
