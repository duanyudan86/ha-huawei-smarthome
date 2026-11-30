"""Profile-based adapter for the 720 purifier 2LGN (720智能空气净化器 3).

Profile: https://smarthome-drcn.dbankcdn.com/device/guide/2LGN/2LGN.json
型号 KJ600F-E600s / 柒贰零 / protocolType=WiFi (deviceTypeId 013 空气净化器)

实体划分(与 2P3N 净化器适配器同构,降低维护成本;本机没有 airQuality /
ambientLight / lightSwitch / workStatus / monitoringSwitch / autoFanSwitch 服务,
对应实体由 has_service 守卫自动跳过):
  * fan            主机         -> switch.on + fan.gear + mode.mode
                                   电源 / 档位 1..5 -> 20..100% / 预设 自动·睡眠·节能
  * switch         童锁         -> childLockSwitch.on
  * switch         按键音       -> keytoneSwitch.on
  * switch         除菌         -> UVSwitch.on          (Profile descCh 为除菌)
  * switch         负离子       -> anionSwitch.on
  * switch         屏幕         -> screenSwitch.on      位掩码: bit0=1 熄屏, 只翻 bit0
  * switch         自动风速     -> fan.gear == 0        无独立字段, H5 autoFanClick 写 0
  * select         净化模式     -> mode.mode            0 手动/1 自动/2 睡眠/100 节能
  * select         待机PM2.5阈值 -> stbyMonitor.offPm25Value
                                 0 不设置 / 5 / 15 / 25 / 35 / 45 / 55 / 65
  * select         唤醒PM2.5阈值 -> stbyMonitor.onPm25Value
                                 0 不设置 / 15 / 35 / 75
  * number         待机甲醛阈值 -> stbyMonitor.offHCHOValue (0-5000 µg/m³)
  * number         唤醒甲醛阈值 -> stbyMonitor.onHCHOValue  (0-5000 µg/m³)
  * sensor         室内PM2.5    -> pm25.current        (µg/m³)
  * sensor         空气质量     -> pm25.level          (优/良/差)
  * sensor         甲醛         -> hcho.current        (µg/m³, 本机 H5 不做 /1e3)
  * sensor         甲醛等级     -> hcho.level          (理想/一般/有害/严重有害)
  * sensor         温度         -> userInformations.temperature (云端已换算, 直接透传 ℃)
  * sensor         湿度         -> humidity.current    (%RH)
  * sensor         累计净化空气量 -> cav.current        (m³, total_increasing)
  * sensor         累计过滤颗粒物 -> cmw.weight         (mg, total_increasing)
  * sensor         滤芯寿命     -> filterElement1.leftPercentage (%)
  * sensor         滤芯剩余时长 -> filterElement1.leftTime (h)
  * sensor         故障         -> faultDetection.code  (枚举文本)
  * binary_sensor  运行异常     -> faultDetection.status != 0 (problem)
  * binary_sensor  滤芯告警     -> filterElement1.alarm != 0  (problem)
  * button         滤芯复位     -> filterElement1.reset=1

写命令证据 (官方 App H5 插件 smarthome-drcn.dbankcdn.com/device/guide/2LGN/h5_001/,
main bundle + chunk 0/5/6; 每个 ``$store.dispatch("setDevInfo", {sid:{field}})``):

    controlAppliance  -> {switch:{on:1-N}}                    电源开关
    onGearChange      -> {fan:{gear:A+1}}                     档位 1..5
    clickFanBtn       -> 非手动模式先 {mode:{mode:0}}, 再写 fan.gear
    autoFanClick      -> {fan:{gear:0}}                       自动风速
    autoClick         -> {mode:{mode:1}}                      自动
    sleepClick        -> {mode:{mode:2}}                      睡眠
    smartClick        -> {mode:{mode:100}}                    节能
    switchRes(lock)   -> {childLockSwitch:{on:N}}             童锁
    openBeep          -> {keytoneSwitch:{on:N}}               按键音
    anionClick        -> {anionSwitch:{on:N}}                 负离子
    uvClick           -> {UVSwitch:{on:N}}                    除菌
    screenClick       -> {screenSwitch:{on:N}}                熄屏位 (0/1 翻转)
    节能页保存        -> {stbyMonitor:{onPm25Value, onHCHOValue,
                        offPm25Value, offHCHOValue}}           四字段一次下发
    节能页单字段改动  -> {stbyMonitor:{onHCHOValue:X}} 等单字段下发
    ChangeFilter 确认 -> {filterElement1:{reset:1}}           滤芯复位

读换算 (缩放依据 Profile 显式声明的 divisor 字段, 不从范围推断):
    userInformations.temperature  Profile 声明 divisor=100 且量程 -40..100,
                       但真机 MQTT 上报已经是摄氏度(2026-12-01 实测原始值 21),
                       再除一次会得到 0.21 ℃; 故直接透传, 只有数值超出 ℃ 量程
                       (|v|>100, 个别固件报未换算的 2100)才按 divisor 回退
    pm25.current / hcho.current / humidity.current  原样 (H5 同样原样显示)
    cav.current         原样 m³ (H5 统计页只做 *1e4 后取整, 属渲染层换算;
                        2P3N 的 *1000 规则不适用于本机)
    cmw.weight          原样 mg (Profile 未给 unit, H5 文案为「毫克」)
    filterElement1.leftTime  原样 h

模式与档位语义: mode 0 手动(档位直控) / 1 自动 / 2 睡眠 / 100 节能; fan.gear 的 0 是
自动档而不是 1 档之前的空档, 所以 gear=0 时 HA 侧 percentage 显示 None, 自动档另由
「自动风速」switch 表达. 写档位时若当前不在手动模式, 先补一发 {mode:{mode:0}} (顺序
取自 H5 clickFanBtn 的既有路径; App 中那是两次点击, 连续下发的兼容性属待验证项).
百分比/预设写入前设备若为关, 先发 switch.on=1 再发目标值.

阈值文本: stbyMonitor 的选项保留 Profile descCh 原文 (如「≤25 推荐」「≥35 35到75表示
良」), 不做覆写——App 节能页显示的 >0.04/>0.06/>0.08/>0.15 是甲醛阈值换算成 mg/m³ 后
的另一套档位 (乘 1000 才是线上 µg/m³ 值), 没有用户核实的文本时不引入覆写表.

验证状态(2026-12-01, 离线建模):
  * 字段范围 / 枚举 / 单位全部取自产品 Profile, 写路径逐条对齐 H5 的 dispatch 点.
  * 未做实机回归: 状态回显与每条控制命令待设备侧复测, 重点是 screenSwitch 的位语义
    (H5 里 bit0=1 为熄屏, 与 2P3N 的布尔屏幕开关不同) 与 stbyMonitor 四个阈值.

未做实体:
    humidity.level      与 humidity.current 重复, 本机无加湿能力, 舒适度文本无增益.
    userInformations.realtimeFan  仅用于「自动风速」退出时折算目标档位, 与 fan 的
                        percentage 重复, 不单独建 sensor.
    userFunctions / timer / city.code / update / netInfo
                        App 侧定时与可视化配置、OTA、隐私字段(BSSID/SSID/IP).
    cmw.weight 量纲     Profile 未声明 unit, 按 H5 文案取 mg; 若实机为其它量纲需修正.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any

_TEMPERATURE_LIMIT = 100.0
"""℃ 量程上限, 用于判断云端温度是否已换算(见 _normalize_temperature)."""

from .api import EntitySpec
from .context import DeviceContext

_GEAR_AUTO = 0
_GEAR_MIN = 1
_GEAR_MAX = 5
_PRESET_LABELS = ("自动", "睡眠", "节能")
_MANUAL_LABEL = "手动"
_SCREEN_OFF_MASK = 1
_SCREEN_BRIGHTNESS_MASK = 0xFE


def _service(profile: Mapping[str, Any], sid: str) -> Mapping[str, Any] | None:
    for service in profile.get("services", ()):
        if isinstance(service, Mapping) and service.get("serviceId") == sid:
            return service
    return None


def _field(
    profile: Mapping[str, Any],
    sid: str,
    name: str,
) -> Mapping[str, Any] | None:
    service = _service(profile, sid)
    if service is None:
        return None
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
        if value.casefold() in {"1", "true", "on"}:
            return True
        if value.casefold() in {"0", "false", "off"}:
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return None


def _divisor(profile: Mapping[str, Any], sid: str, name: str) -> float:
    """读取 Profile 声明的 divisor; 缺省或非法时返回 1.0."""

    field = _field(profile, sid, name)
    raw = field.get("divisor") if field is not None else None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 1.0
    return value or 1.0


def _normalize_temperature(value: float, divisor: float) -> float:
    """把云端温度换算成摄氏度.

    Profile 给 ``userInformations.temperature`` 声明了 ``divisor=100``、量程
    -40..100, 但真机 MQTT 上报的已经是摄氏度(2026-12-01 实测: 原始值 21 应当
    显示 21 ℃), 再按 divisor 除一次会变成 0.21 ℃. 因此以观测值为准: 只有数值
    明显落在 ℃ 量程之外(个别固件报未换算的 2100)时才回退到 divisor.
    """

    if abs(value) > _TEMPERATURE_LIMIT:
        return value / divisor
    return value


def _enum_labels(field: Mapping[str, Any]) -> dict[str, str]:
    labels: dict[str, str] = {}
    for option in field.get("enumList", ()) or ():
        if not isinstance(option, Mapping):
            continue
        key = option.get("enumVal")
        if key is None:
            continue
        labels[str(key)] = str(option.get("descCh") or option.get("enumVal"))
    return labels


def _enum_key(value: Any) -> str | None:
    number = _number(value)
    return str(int(number)) if number is not None else (
        value if isinstance(value, str) else None
    )


def _enum_label(field: Mapping[str, Any], value: Any) -> str | None:
    """Map a raw characteristic value to its Profile enum label."""

    if value is None or isinstance(value, bool):
        return None
    return _enum_labels(field).get(_enum_key(value) or "")


def _enum_payload(label: str, field: Mapping[str, Any]) -> int | str | None:
    """Convert a display label back to its wire value (int when numeric)."""

    for key, text in _enum_labels(field).items():
        if text == label:
            try:
                return int(float(key))
            except (TypeError, ValueError):
                return key
    return None


def _flag_state(sid: str, field_name: str):
    def state(device: DeviceContext) -> Mapping[str, Any]:
        return {"is_on": _bool(device.value(sid, field_name))}

    return state


def _flag_action(sid: str, field_name: str, on_value: int):
    """Pre-bind the written value: switch platforms invoke actions with data={}."""

    async def action(context: DeviceContext, data: Mapping[str, Any]) -> None:
        del data
        await context.async_send_service(sid, {field_name: on_value})

    return action


def _make_switch(
    context: DeviceContext,
    profile: Mapping[str, Any],
    sid: str,
    field_name: str,
    key: str,
    name: str,
) -> EntitySpec | None:
    if not context.has_service(sid):
        return None
    if _field(profile, sid, field_name) is None:
        return None
    return EntitySpec(
        platform="switch",
        key=key,
        name=name,
        state=_flag_state(sid, field_name),
        metadata={},
        actions={
            "turn_on": _flag_action(sid, field_name, 1),
            "turn_off": _flag_action(sid, field_name, 0),
        },
    )


def _make_enum_select(
    context: DeviceContext,
    profile: Mapping[str, Any],
    sid: str,
    field_name: str,
    key: str,
    name: str,
) -> EntitySpec | None:
    """Shared builder for one enum characteristic exposed as a select."""

    if not context.has_service(sid):
        return None
    field = _field(profile, sid, field_name)
    if field is None:
        return None
    labels = _enum_labels(field)
    options = tuple(
        labels[str(option.get("enumVal"))]
        for option in field.get("enumList", ()) or ()
        if isinstance(option, Mapping)
        and option.get("enumVal") is not None
        and str(option.get("enumVal")) in labels
    )
    if not options:
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        return {"current_option": _enum_label(field, device.value(sid, field_name))}

    async def select_option(
        context: DeviceContext,
        data: Mapping[str, Any],
        field: Mapping[str, Any] = field,
        field_name: str = field_name,
    ) -> None:
        value = _enum_payload(str(data.get("option") or ""), field)
        if value is None:
            raise ValueError(
                f"2LGN unknown {field_name} option: {data.get('option')!r}"
            )
        await context.async_send_service(sid, {field_name: value})

    return EntitySpec(
        platform="select",
        key=key,
        name=name,
        state=state,
        metadata={"options": options},
        actions={"select_option": select_option},
    )


def _make_sensor(
    context: DeviceContext,
    profile: Mapping[str, Any],
    sid: str,
    field_name: str,
    key: str,
    name: str,
    unit: str | None = None,
    device_class: str | None = None,
    state_class: str | None = None,
    scale: float | Callable[[float], float] | None = None,
) -> EntitySpec | None:
    if not context.has_service(sid):
        return None
    if _field(profile, sid, field_name) is None:
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        number = _number(device.value(sid, field_name))
        if number is None:
            return {"native_value": None}
        if scale is None:
            return {"native_value": number}
        scaled = scale(number) if callable(scale) else number * scale
        return {"native_value": round(scaled, 3)}

    metadata: dict[str, Any] = {}
    if unit:
        metadata["unit"] = unit
    if device_class:
        metadata["device_class"] = device_class
    if state_class:
        metadata["state_class"] = state_class
    return EntitySpec(
        platform="sensor",
        key=key,
        name=name,
        state=state,
        metadata=metadata,
    )


def _make_enum_sensor(
    context: DeviceContext,
    profile: Mapping[str, Any],
    sid: str,
    field_name: str,
    key: str,
    name: str,
) -> EntitySpec | None:
    """Expose one enum characteristic as a label sensor (Profile descCh)."""

    if not context.has_service(sid):
        return None
    field = _field(profile, sid, field_name)
    if field is None:
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        return {"native_value": _enum_label(field, device.value(sid, field_name))}

    return EntitySpec(
        platform="sensor",
        key=key,
        name=name,
        state=state,
        metadata={},
    )


def _make_number(
    context: DeviceContext,
    profile: Mapping[str, Any],
    sid: str,
    field_name: str,
    key: str,
    name: str,
    unit: str | None = None,
    entity_category: str | None = "config",
) -> EntitySpec | None:
    """Expose one numeric characteristic as a number entity (range from Profile)."""

    if not context.has_service(sid):
        return None
    field = _field(profile, sid, field_name)
    if field is None:
        return None
    minimum = _number(field.get("min"))
    maximum = _number(field.get("max"))
    if minimum is None or maximum is None or maximum <= minimum:
        return None
    step = _number(field.get("step")) or 1
    integral = float(step).is_integer()

    def state(device: DeviceContext) -> Mapping[str, Any]:
        return {"native_value": _number(device.value(sid, field_name))}

    async def set_value(context: DeviceContext, data: Mapping[str, Any]) -> None:
        number = _number(data.get("value"))
        if number is None:
            raise ValueError(
                f"2LGN {key} expects a numeric value: {data.get('value')!r}"
            )
        value = min(max(float(number), float(minimum)), float(maximum))
        await context.async_send_service(
            sid,
            {field_name: int(round(value)) if integral else round(value, 3)},
        )

    metadata: dict[str, Any] = {
        "min": float(minimum),
        "max": float(maximum),
        "step": float(step),
    }
    if unit:
        metadata["unit"] = unit
    if entity_category:
        metadata["entity_category"] = entity_category
    return EntitySpec(
        platform="number",
        key=key,
        name=name,
        state=state,
        metadata=metadata,
        actions={"set_value": set_value},
    )


def _is_on(device: DeviceContext) -> bool:
    return bool(_bool(device.value("switch", "on")))


def _gear_to_percentage(value: Any) -> int | None:
    """gear -> percentage; gear 0 是自动档, 由「自动风速」switch 表达."""

    number = _number(value)
    if number is None or number <= _GEAR_AUTO:
        return None
    number = min(max(number, _GEAR_MIN), _GEAR_MAX)
    return round(number * 100 / _GEAR_MAX)


def _percentage_to_gear(value: Any) -> int:
    number = _number(value)
    if number is None:
        return _GEAR_MIN
    number = min(max(float(number), 0.0), 100.0)
    return min(_GEAR_MAX, max(_GEAR_MIN, math.ceil(number * _GEAR_MAX / 100)))


def _preset_value(mode_field: Mapping[str, Any] | None) -> dict[str, int]:
    """Map preset labels to wire values using the Profile mode enum."""

    if mode_field is None:
        return {}
    labels = _enum_labels(mode_field)
    values: dict[str, int] = {}
    for label in _PRESET_LABELS:
        for key, text in labels.items():
            if text == label:
                number = _number(key)
                if number is not None:
                    values[label] = int(number)
    return values


def _mode_preset(mode_field: Mapping[str, Any] | None, value: Any) -> str | None:
    """Map the current mode to a fan preset label; 手动 returns None."""

    if mode_field is None:
        return None
    label = _enum_label(mode_field, value)
    return label if label in _PRESET_LABELS else None


class Product2LGNAdapter:
    """Keep all 2LGN entity and command choices in this file."""

    prod_id = "2LGN"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        profile = context.profile
        if profile is None or not context.has_service("switch"):
            return ()
        entities: list[EntitySpec | None] = [self._fan_entity(context, profile)]
        entities.extend(self._switch_entities(context, profile))
        entities.extend(self._sensor_entities(context, profile))
        entities.extend(self._select_entities(context, profile))
        entities.extend(self._number_entities(context, profile))
        entities.extend(self._filter_entities(context, profile))
        return tuple(entity for entity in entities if entity is not None)

    # ---------------------------------------------------------------- fan

    def _fan_entity(
        self,
        context: DeviceContext,
        profile: Mapping[str, Any],
    ) -> EntitySpec | None:
        if not context.has_service("fan"):
            return None
        gear_field = _field(profile, "fan", "gear")
        if gear_field is None:
            return None
        mode_field = _field(profile, "mode", "mode")
        preset_values = _preset_value(mode_field)
        manual_value = (
            _enum_payload(_MANUAL_LABEL, mode_field) if mode_field is not None else None
        )

        def fan_state(device: DeviceContext) -> Mapping[str, Any]:
            return {
                "is_on": _bool(device.value("switch", "on")),
                "percentage": _gear_to_percentage(device.value("fan", "gear")),
                "preset_mode": _mode_preset(mode_field, device.value("mode", "mode")),
            }

        async def ensure_on(context: DeviceContext) -> None:
            if not _is_on(context):
                await context.async_send_service("switch", {"on": 1})

        async def write_gear(
            context: DeviceContext,
            percentage: Any,
        ) -> None:
            number = _number(percentage)
            if number is None:
                raise ValueError(f"2LGN invalid fan percentage: {percentage!r}")
            if number <= 0:
                await context.async_send_service("switch", {"on": 0})
                return
            gear = _percentage_to_gear(number)
            # Keep the written gear inside the Profile enum range.
            gear = min(
                max(gear, _number(gear_field.get("min")) or _GEAR_MIN, _GEAR_MIN),
                _number(gear_field.get("max")) or _GEAR_MAX,
            )
            # 非手动模式下标位不生效, 先切手动 (H5 clickFanBtn 的既有顺序).
            if manual_value is not None:
                current_mode = _number(context.value("mode", "mode"))
                if current_mode != manual_value:
                    await context.async_send_service(
                        "mode", {"mode": manual_value}
                    )
            await context.async_send_service("fan", {"gear": gear})

        async def write_mode(
            context: DeviceContext,
            preset: Any,
        ) -> None:
            value = preset_values.get(str(preset or ""))
            if value is None:
                raise ValueError(f"2LGN unknown preset mode: {preset!r}")
            await context.async_send_service("mode", {"mode": value})

        async def turn_on(
            context: DeviceContext,
            data: Mapping[str, Any],
        ) -> None:
            # Write the power switch once: the inner writers must not re-send
            # it, because the local state only updates after the device
            # reports back (repeat same-value writes can be rejected).
            if not _is_on(context):
                await context.async_send_service("switch", {"on": 1})
            if data.get("percentage") is not None:
                await write_gear(context, data["percentage"])
            if data.get("preset_mode") is not None:
                await write_mode(context, data["preset_mode"])

        async def turn_off(
            context: DeviceContext,
            data: Mapping[str, Any],
        ) -> None:
            del data
            await context.async_send_service("switch", {"on": 0})

        async def set_percentage(
            context: DeviceContext,
            data: Mapping[str, Any],
        ) -> None:
            await ensure_on(context)
            await write_gear(context, data.get("percentage"))

        async def set_preset_mode(
            context: DeviceContext,
            data: Mapping[str, Any],
        ) -> None:
            await ensure_on(context)
            await write_mode(context, data.get("preset_mode"))

        return EntitySpec(
            platform="fan",
            key="purifier",
            name=None,
            state=fan_state,
            metadata={
                "supports_percentage": True,
                "percentage_step": round(100 / _GEAR_MAX),
                "preset_modes": tuple(
                    label for label in _PRESET_LABELS if label in preset_values
                ),
            },
            actions={
                "turn_on": turn_on,
                "turn_off": turn_off,
                "set_percentage": set_percentage,
                "set_preset_mode": set_preset_mode,
            },
        )

    # ------------------------------------------------------------- switch

    def _switch_entities(
        self,
        context: DeviceContext,
        profile: Mapping[str, Any],
    ) -> tuple[EntitySpec | None, ...]:
        return (
            _make_switch(context, profile, "childLockSwitch", "on", "child_lock", "童锁"),
            _make_switch(context, profile, "keytoneSwitch", "on", "key_tone", "按键音"),
            _make_switch(context, profile, "UVSwitch", "on", "uv", "除菌"),
            _make_switch(context, profile, "anionSwitch", "on", "anion", "负离子"),
            self._screen_switch_spec(context, profile),
            self._auto_fan_switch_spec(context, profile),
        )

    def _screen_switch_spec(
        self,
        context: DeviceContext,
        profile: Mapping[str, Any],
    ) -> EntitySpec | None:
        """屏幕: screenSwitch.on 是位掩码 (bit0=1 熄屏, bit1-2 亮度档), 只翻 bit0."""

        if not context.has_service("screenSwitch"):
            return None
        if _field(profile, "screenSwitch", "on") is None:
            return None

        def state(device: DeviceContext) -> Mapping[str, Any]:
            value = _number(device.value("screenSwitch", "on"))
            if value is None:
                return {"is_on": None}
            return {"is_on": int(value) & _SCREEN_OFF_MASK == 0}

        async def write(context: DeviceContext, screen_on: bool) -> None:
            current = _number(context.value("screenSwitch", "on")) or 0
            brightness = int(current) & _SCREEN_BRIGHTNESS_MASK
            target = brightness if screen_on else brightness | _SCREEN_OFF_MASK
            await context.async_send_service("screenSwitch", {"on": target})

        async def turn_on(
            context: DeviceContext,
            data: Mapping[str, Any],
        ) -> None:
            del data
            await write(context, True)

        async def turn_off(
            context: DeviceContext,
            data: Mapping[str, Any],
        ) -> None:
            del data
            await write(context, False)

        return EntitySpec(
            platform="switch",
            key="screen",
            name="屏幕",
            state=state,
            metadata={},
            actions={"turn_on": turn_on, "turn_off": turn_off},
        )

    def _auto_fan_switch_spec(
        self,
        context: DeviceContext,
        profile: Mapping[str, Any],
    ) -> EntitySpec | None:
        """自动风速: 本机无独立字段, fan.gear=0 即自动档 (H5 autoFanClick)."""

        if not (context.has_service("fan") and context.has_service("switch")):
            return None
        if _field(profile, "fan", "gear") is None:
            return None

        def state(device: DeviceContext) -> Mapping[str, Any]:
            gear = _number(device.value("fan", "gear"))
            return {"is_on": gear is not None and int(gear) == _GEAR_AUTO}

        async def turn_on(
            context: DeviceContext,
            data: Mapping[str, Any],
        ) -> None:
            del data
            if not _is_on(context):
                await context.async_send_service("switch", {"on": 1})
            await context.async_send_service("fan", {"gear": _GEAR_AUTO})

        async def turn_off(
            context: DeviceContext,
            data: Mapping[str, Any],
        ) -> None:
            del data
            # H5 从自动档退出时用 currentGear+1 猜目标档; 这里按实时风速折算最近
            # 档位, 实时风速为 0 (设备未运行) 或字段缺失时落到 1 档.
            gear = _percentage_to_gear(
                context.value("userInformations", "realtimeFan")
            )
            await context.async_send_service("fan", {"gear": gear})

        return EntitySpec(
            platform="switch",
            key="auto_fan",
            name="自动风速",
            state=state,
            metadata={},
            actions={"turn_on": turn_on, "turn_off": turn_off},
        )

    # ------------------------------------------------------------- sensor

    def _sensor_entities(
        self,
        context: DeviceContext,
        profile: Mapping[str, Any],
    ) -> tuple[EntitySpec | None, ...]:
        entities: list[EntitySpec | None] = [
            _make_sensor(
                context, profile, "pm25", "current", "pm25", "室内PM2.5",
                unit="µg/m³", device_class="pm25", state_class="measurement",
            ),
            _make_sensor(
                context, profile, "hcho", "current", "hcho", "甲醛",
                unit="µg/m³", state_class="measurement",
            ),
            _make_sensor(
                context, profile, "userInformations", "temperature",
                "temperature", "温度",
                unit="°C", device_class="temperature", state_class="measurement",
                scale=lambda value: _normalize_temperature(
                    value, _divisor(profile, "userInformations", "temperature")
                ),
            ),
            _make_sensor(
                context, profile, "humidity", "current", "humidity", "湿度",
                unit="%", device_class="humidity", state_class="measurement",
            ),
            _make_sensor(
                context, profile, "cav", "current", "clean_air_volume", "累计净化空气量",
                unit="m³", state_class="total_increasing",
            ),
            _make_sensor(
                context, profile, "cmw", "weight", "filtered_particles", "累计过滤颗粒物",
                unit="mg", state_class="total_increasing",
            ),
            _make_enum_sensor(
                context, profile, "pm25", "level", "air_quality", "空气质量",
            ),
            _make_enum_sensor(
                context, profile, "hcho", "level", "hcho_level", "甲醛等级",
            ),
        ]
        # 故障码与运行状态成对出现: 文本给 sensor, 0/1 给 problem binary_sensor.
        if context.has_service("faultDetection"):
            code_field = _field(profile, "faultDetection", "code")

            def fault_state(
                device: DeviceContext,
                field: Mapping[str, Any] | None = code_field,
            ) -> Mapping[str, Any]:
                return {
                    "native_value": _enum_label(
                        field or {}, device.value("faultDetection", "code")
                    )
                }

            def fault_on(device: DeviceContext) -> Mapping[str, Any]:
                status = _number(device.value("faultDetection", "status"))
                return {"is_on": status is not None and status != 0}

            entities.extend(
                (
                    EntitySpec(
                        platform="sensor",
                        key="fault",
                        name="故障",
                        state=fault_state,
                    ),
                    EntitySpec(
                        platform="binary_sensor",
                        key="fault_status",
                        name="运行异常",
                        state=fault_on,
                        metadata={"device_class": "problem"},
                    ),
                )
            )
        return tuple(entities)

    # ------------------------------------------------------------- select

    def _select_entities(
        self,
        context: DeviceContext,
        profile: Mapping[str, Any],
    ) -> tuple[EntitySpec | None, ...]:
        return (
            _make_enum_select(
                context, profile, "mode", "mode", "purify_mode", "净化模式"
            ),
            _make_enum_select(
                context, profile, "stbyMonitor", "offPm25Value",
                "standby_pm25", "待机PM2.5阈值",
            ),
            _make_enum_select(
                context, profile, "stbyMonitor", "onPm25Value",
                "wake_pm25", "唤醒PM2.5阈值",
            ),
        )

    # ------------------------------------------------------------- number

    def _number_entities(
        self,
        context: DeviceContext,
        profile: Mapping[str, Any],
    ) -> tuple[EntitySpec | None, ...]:
        return (
            _make_number(
                context, profile, "stbyMonitor", "offHCHOValue",
                "standby_hcho", "待机甲醛阈值", unit="µg/m³",
            ),
            _make_number(
                context, profile, "stbyMonitor", "onHCHOValue",
                "wake_hcho", "唤醒甲醛阈值", unit="µg/m³",
            ),
        )

    # ------------------------------------------------------------- filter

    def _filter_entities(
        self,
        context: DeviceContext,
        profile: Mapping[str, Any],
    ) -> tuple[EntitySpec | None, ...]:
        if not context.has_service("filterElement1"):
            return ()
        alarm_field = _field(profile, "filterElement1", "alarm")
        entities: list[EntitySpec | None] = [
            _make_sensor(
                context, profile, "filterElement1", "leftPercentage",
                "filter_life", "滤芯寿命",
                unit="%", state_class="measurement",
            ),
            _make_sensor(
                context, profile, "filterElement1", "leftTime",
                "filter_left_time", "滤芯剩余时长",
                unit="h", state_class="measurement",
            ),
        ]
        if alarm_field is not None:

            def alarm_state(device: DeviceContext) -> Mapping[str, Any]:
                alarm = _number(device.value("filterElement1", "alarm"))
                return {"is_on": alarm is not None and alarm != 0}

            entities.append(
                EntitySpec(
                    platform="binary_sensor",
                    key="filter_alarm",
                    name="滤芯告警",
                    state=alarm_state,
                    metadata={"device_class": "problem"},
                )
            )
        if _field(profile, "filterElement1", "reset") is not None:

            async def reset_filter(
                context: DeviceContext,
                data: Mapping[str, Any],
            ) -> None:
                del data
                await context.async_send_service("filterElement1", {"reset": 1})

            entities.append(
                EntitySpec(
                    platform="button",
                    key="filter_reset",
                    name="滤芯复位",
                    state=lambda device: {},
                    metadata={},
                    actions={"press": reset_filter},
                )
            )
        return tuple(entities)


ADAPTER = Product2LGNAdapter()
