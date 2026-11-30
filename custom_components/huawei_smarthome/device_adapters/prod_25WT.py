"""Profile-based adapter for the OPPLE bedside lamp 25WT (华为智选 欧普智能床头台灯).

Profile: https://smarthome-drcn.dbankcdn.com/device/guide/25WT/25WT.json
型号 MW001-15CF / 欧普 / protocolType=WiFi

实体划分(与 2BNN 台灯适配器同构,降低维护成本):
  * light        主灯(开关 + 亮度;彩光模式下支持 rgb_color,动态 color_mode)
  * select       灯光模式  -> lightMode.mode        (0 白光 / 1 彩光 / 2 流光)
  * select       白光模式  -> whiteLightMode.modeSet (0 夜灯 / 1 阅屏 / 2 阅览 / 3 伴眠)
  * select       彩光模式  -> colourLightMode.modeSet(0 科技 / 1 健康 / 2 时尚 / 3 舒适)
  * select       流光效果  -> streamer.modeSet       (10 种,选择即切流光模式)
  * number       流光间隔  -> streamer.interval      (20-40)
  * switch       节日效果  -> streamer.festival
  * switch       夜间唤醒  -> nightWakeup.enable
  * number       夜间唤醒开始/结束 -> nightWakeup.start/end (0-1440, 距 0 点分钟数)
  * switch       闹钟开关  -> alarmSetting.enable
  * text         闹钟名称  -> alarmSetting.alarmName
  * number       闹钟时间  -> alarmSetting.start     (0-1440, 距 0 点分钟数)
  * number       蜂鸣音量  -> alarmSetting.buzzer    (1-100)
  * select       提前唤醒  -> alarmSetting.preWakeUp (5/15/30/45 分钟)
  * select       响铃时长  -> alarmSetting.ring      (5/10/15 分钟)
  * select       贪睡间隔  -> alarmSetting.sleeping  (5/10/15 分钟)
  * select       贪睡次数  -> alarmSetting.sleepingNum (1/3/5 次)
  * sensor×3     夜灯/伴眠/其他时长等级 -> dataStatistics (0-5, 诊断)

文本覆写:lightMode.mode 的 Profile descCh 为「日光」,智慧生活 App 实际显示
「白光」(用户核实,2026-11-29),以覆写表 _LIGHT_MODE_LABELS 对齐 App 文本。

验证状态(2026-11-29):
  * 已真机验证:主灯开关/亮度、RGB 选色(逐键下发)、白光/彩光模式切换、
    流光效果切换、夜间唤醒——状态回显正常(用户实测确认),控制路径经两轮
    对抗审查。
  * 闹钟组与统计 sensor:实体已上线、状态回显正常;下发路径与主灯同构
    (单特征单信封),待用户按 App 对照复测。
  * 已知限制:lightMode.mode 无 "report" 标志,「灯光模式」select 的状态回显
    可能长期 unknown(灯实体有 RGB 非零推断兜底);控制不受影响,仅状态显示。

未做实体: streamer.customType/colourset/name/preview(自定义流光编辑协议,App 内
操作)、alarmSetting.week(周重复位掩码,bit 含义 Profile 未给,未验证)、
alarmSetting.action/num、dataStatistics.nightWakeupNum(min=max=1 恒定值,
无信息量)、timer/delay(定时对象,上游作者确认下发即执行的坑)、update
(集成无 update 平台包装器)、netInfo(隐私字段,云端不上报)。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_SWITCH_SID = "switch"
_SWITCH_FIELD = "on"
_BRIGHTNESS_SID = "brightness"
_BRIGHTNESS_FIELD = "brightness"
_LIGHT_MODE_SID = "lightMode"
_LIGHT_MODE_FIELD = "mode"
_WHITE_MODE_SID = "whiteLightMode"
_WHITE_MODE_FIELD = "modeSet"
_COLOUR_MODE_SID = "colourLightMode"
_COLOUR_MODE_FIELD = "modeSet"
_COLOUR_SID = "colour"
_STREAMER_SID = "streamer"
_STREAMER_MODE_FIELD = "modeSet"
_STREAMER_INTERVAL_FIELD = "interval"
_STREAMER_FESTIVAL_FIELD = "festival"
_WAKEUP_SID = "nightWakeup"
_WAKEUP_ENABLE_FIELD = "enable"
_WAKEUP_START_FIELD = "start"
_WAKEUP_END_FIELD = "end"
_ALARM_SID = "alarmSetting"
_ALARM_ENABLE_FIELD = "enable"
_ALARM_NAME_FIELD = "alarmName"
_ALARM_START_FIELD = "start"
_ALARM_PREWAKE_FIELD = "preWakeUp"
_ALARM_RING_FIELD = "ring"
_ALARM_SLEEP_FIELD = "sleeping"
_ALARM_SNOOZE_FIELD = "sleepingNum"
_ALARM_BUZZER_FIELD = "buzzer"
_STATS_SID = "dataStatistics"

# App 权威文本:Profile descCh「日光」与智慧生活 App 显示不符,按用户核实覆写
_LIGHT_MODE_LABELS = {"0": "白光", "1": "彩光", "2": "流光"}


def _field(
    profile: Mapping[str, Any],
    sid: str,
    name: str,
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
        text = value.strip().casefold()
        if text in {"1", "true", "on"}:
            return True
        if text in {"0", "false", "off"}:
            return False
        return None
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


def _payload_number(value: Any, field: Mapping[str, Any]) -> int | float:
    number = _number(value)
    if number is None:
        raise ValueError("25WT value must be numeric")
    if str(field.get("characteristicType") or "").casefold() in {
        "int",
        "integer",
        "enum",
    }:
        return int(round(number))
    return int(number) if float(number).is_integer() else number


def _enum_options(field: Mapping[str, Any]) -> tuple[tuple[str, Any], ...]:
    options: list[tuple[str, Any]] = []
    for item in field.get("enumList", ()):
        if not isinstance(item, Mapping) or item.get("enumVal") is None:
            continue
        label = item.get("descCh") or item.get("descEn") or item["enumVal"]
        options.append((str(label), item["enumVal"]))
    return tuple(options)


def _enum_label(field: Mapping[str, Any], value: Any) -> str | None:
    number = _number(value)
    for label, raw in _enum_options(field):
        if number is not None and _number(raw) == number:
            return label
        if str(raw) == str(value):
            return label
    return None


# --------------------------------------------------------------------------
# 实体构造器
# --------------------------------------------------------------------------


def _bool_switch(
    sid: str,
    field: str,
    key: str,
    name: str,
    *,
    category: str | None = None,
) -> EntitySpec:
    async def turn_on(device: DeviceContext, _data: Mapping[str, Any]) -> None:
        await device.async_send_service(sid, {field: 1})

    async def turn_off(device: DeviceContext, _data: Mapping[str, Any]) -> None:
        await device.async_send_service(sid, {field: 0})

    return EntitySpec(
        platform="switch",
        key=key,
        name=name,
        state=lambda device: {"is_on": _bool(device.value(sid, field))},
        metadata={"entity_category": category} if category else {},
        actions={"turn_on": turn_on, "turn_off": turn_off},
    )


def _int_number(
    sid: str,
    field: str,
    field_meta: Mapping[str, Any],
    key: str,
    name: str,
    minimum: float,
    maximum: float,
    *,
    unit: str | None = None,
    step: float = 1,
    category: str = "config",
) -> EntitySpec:
    async def set_value(device: DeviceContext, data: Mapping[str, Any]) -> None:
        value = _number(data.get("value"))
        if value is None:
            raise ValueError(f"25WT {key} expects a numeric value")
        clamped = min(max(float(value), minimum), maximum)
        await device.async_send_service(
            sid,
            {field: _payload_number(clamped, field_meta)},
        )

    metadata: dict[str, Any] = {
        "min": minimum,
        "max": maximum,
        "step": step,
        "entity_category": category,
    }
    if unit:
        metadata["unit"] = unit
    return EntitySpec(
        platform="number",
        key=key,
        name=name,
        state=lambda device: {"native_value": _number(device.value(sid, field))},
        metadata=metadata,
        actions={"set_value": set_value},
    )


def _raw_sensor_diag(
    sid: str,
    field: str,
    key: str,
    name: str,
) -> EntitySpec:
    return EntitySpec(
        platform="sensor",
        key=key,
        name=name,
        state=lambda device: {"native_value": _number(device.value(sid, field))},
        metadata={"entity_category": "diagnostic"},
    )


def _make_text(
    sid: str,
    field: str,
    key: str,
    name: str,
    *,
    max_length: int = 32,
    category: str = "config",
) -> EntitySpec:
    async def set_value(device: DeviceContext, data: Mapping[str, Any]) -> None:
        value = data.get("value")
        if not isinstance(value, str):
            raise ValueError(f"25WT {key} expects a string value")
        await device.async_send_service(sid, {field: value[:max_length]})

    return EntitySpec(
        platform="text",
        key=key,
        name=name,
        state=lambda device: {"native_value": device.value(sid, field)},
        metadata={
            "max": max_length,
            "entity_category": category,
        },
        actions={"set_value": set_value},
    )


def _make_select(
    sid: str,
    field: str,
    field_meta: Mapping[str, Any],
    key: str,
    name: str,
    label_overrides: Mapping[str, str] | None = None,
) -> EntitySpec:
    options = _enum_options(field_meta)
    if label_overrides:
        options = tuple(
            (label_overrides.get(raw, label), raw) for label, raw in options
        )
    label_map = {str(raw): label for label, raw in options}

    async def select_option(device: DeviceContext, data: Mapping[str, Any]) -> None:
        option = str(data.get("option"))
        for label, raw in options:
            if label == option:
                await device.async_send_service(
                    sid,
                    {field: _payload_number(raw, field_meta)},
                )
                return
        raise ValueError(f"25WT {key} unknown option: {option}")

    return EntitySpec(
        platform="select",
        key=key,
        name=name,
        state=lambda device: {
            "current_option": label_map.get(str(device.value(sid, field)))
        },
        metadata={"options": tuple(label for label, _ in options)},
        actions={"select_option": select_option},
    )


# --------------------------------------------------------------------------
# 亮度换算:设备 1-100 <-> HA 1-255
# --------------------------------------------------------------------------


def _device_brightness_to_ha(value: Any, minimum: float, maximum: float) -> int | None:
    number = _number(value)
    if number is None or maximum <= minimum:
        return None
    scaled = (number - minimum) / (maximum - minimum)
    return int(round(1 + scaled * 254))


def _ha_brightness_to_device(value: Any, minimum: float, maximum: float) -> int:
    number = _number(value)
    if number is None:
        raise ValueError("25WT brightness must be numeric")
    number = min(max(float(number), 1), 255)
    scaled = (number - 1) / 254
    return int(round(minimum + scaled * (maximum - minimum)))


class Product25WTAdapter:
    """华为智选 欧普智能床头台灯(MW001)。"""

    prod_id = "25WT"

    def speaker_capabilities(self, context: DeviceContext) -> frozenset[str]:
        return frozenset()

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        profile = context.profile
        if profile is None:
            return ()

        switch = _field(profile, _SWITCH_SID, _SWITCH_FIELD)
        brightness = _field(profile, _BRIGHTNESS_SID, _BRIGHTNESS_FIELD)
        brightness_range = _range(brightness)
        specs: list[EntitySpec] = []

        # ---- 1. 主灯(开关 + 亮度;彩光模式支持 RGB)----
        colour_meta = (
            _field(profile, _COLOUR_SID, "red") is not None
            and _field(profile, _COLOUR_SID, "green") is not None
            and _field(profile, _COLOUR_SID, "blue") is not None
        )
        if switch is not None:
            # HA filter_supported_color_modes 会剔除 implied 的 onoff/brightness:
            # 声明 RGB 即可,亮度仍是通用能力;彩光模式下动态返回 rgb。
            modes: set[str] = {"rgb"} if colour_meta else (
                {"brightness"} if brightness_range else {"onoff"}
            )

            def light_state(device: DeviceContext) -> Mapping[str, Any]:
                mode = _number(device.value(_LIGHT_MODE_SID, _LIGHT_MODE_FIELD))
                current: str | None = None
                rgb = None
                if colour_meta:
                    rgb = tuple(
                        _number(device.value(_COLOUR_SID, ch) or 0)
                        for ch in ("red", "green", "blue")
                    )
                    if mode == 1:
                        current = "rgb"
                    elif mode is None and any(v > 0 for v in rgb):
                        # lightMode.mode 无 report 标志可能不推送;RGB 非零时推断彩光
                        current = "rgb"
                # 日光/流光模式返回 None,包装器 fallback 到已声明的 RGB
                return {
                    "is_on": _bool(device.value(_SWITCH_SID, _SWITCH_FIELD)),
                    "brightness": (
                        _device_brightness_to_ha(
                            device.value(_BRIGHTNESS_SID, _BRIGHTNESS_FIELD),
                            *brightness_range,
                        )
                        if brightness_range is not None and mode != 2
                        else None
                    ),
                    "color_mode": current,
                    "rgb_color": rgb if current == "rgb" else None,
                }

            async def turn_on(
                device: DeviceContext, data: Mapping[str, Any]
            ) -> None:
                # 开灯命令前置:后续 colour/lightMode 失败不影响灯已打开
                await device.async_send_service(_SWITCH_SID, {_SWITCH_FIELD: 1})
                rgb = data.get("rgb_color")
                if colour_meta and rgb:
                    for ch, value in zip(("red", "green", "blue"), rgb):
                        await device.async_send_service(
                            _COLOUR_SID,
                            {ch: _number(value) or 0},
                        )
                    await device.async_send_service(
                        _LIGHT_MODE_SID,
                        {_LIGHT_MODE_FIELD: 1},
                    )
                brightness = data.get("brightness")
                if brightness is not None and brightness_range is not None:
                    await device.async_send_service(
                        _BRIGHTNESS_SID,
                        {
                            _BRIGHTNESS_FIELD: _ha_brightness_to_device(
                                brightness, *brightness_range
                            )
                        },
                    )

            async def turn_off(
                device: DeviceContext, _data: Mapping[str, Any]
            ) -> None:
                await device.async_send_service(_SWITCH_SID, {_SWITCH_FIELD: 0})

            metadata: dict[str, Any] = {
                "supported_color_modes": modes,
            }
            specs.append(
                EntitySpec(
                    platform="light",
                    key="light",
                    name=None,
                    state=light_state,
                    metadata=metadata,
                    actions={"turn_on": turn_on, "turn_off": turn_off},
                )
            )

        # ---- 2. 三个模式(灯光/白光/彩光)----
        for sid, field, key, label, overrides in (
            (_LIGHT_MODE_SID, _LIGHT_MODE_FIELD, "light_mode", "灯光模式", _LIGHT_MODE_LABELS),
            (_WHITE_MODE_SID, _WHITE_MODE_FIELD, "white_mode", "白光模式", None),
            (_COLOUR_MODE_SID, _COLOUR_MODE_FIELD, "colour_mode", "彩光模式", None),
        ):
            field_meta = _field(profile, sid, field)
            if field_meta is None or not _enum_options(field_meta):
                continue
            specs.append(_make_select(sid, field, field_meta, key, label, overrides))

        # ---- 2.5 流光效果(选择即切换到流光模式)----
        streamer_mode = _field(profile, _STREAMER_SID, _STREAMER_MODE_FIELD)
        if streamer_mode is not None and _enum_options(streamer_mode):
            options = _enum_options(streamer_mode)

            async def select_streamer(
                device: DeviceContext, data: Mapping[str, Any]
            ) -> None:
                option = str(data.get("option"))
                for label, raw in options:
                    if label == option:
                        await device.async_send_service(
                            _STREAMER_SID,
                            {_STREAMER_MODE_FIELD: _payload_number(raw, streamer_mode)},
                        )
                        await device.async_send_service(
                            _LIGHT_MODE_SID,
                            {_LIGHT_MODE_FIELD: 2},
                        )
                        return
                raise ValueError(f"25WT streamer unknown option: {option}")

            specs.append(
                EntitySpec(
                    platform="select",
                    key="streamer_effect",
                    name="流光效果",
                    state=lambda device: {
                        "current_option": _enum_label(
                            streamer_mode,
                            device.value(_STREAMER_SID, _STREAMER_MODE_FIELD),
                        )
                    },
                    metadata={"options": tuple(label for label, _ in options)},
                    actions={"select_option": select_streamer},
                )
            )

        # 流光间隔与节日效果独立判定(不依赖 modeSet 是否有枚举)
        interval_meta = _field(profile, _STREAMER_SID, _STREAMER_INTERVAL_FIELD)
        interval_range = _range(interval_meta)
        if interval_meta is not None and interval_range is not None:
            specs.append(
                _int_number(
                    _STREAMER_SID,
                    _STREAMER_INTERVAL_FIELD,
                    interval_meta,
                    "streamer_interval",
                    "流光间隔",
                    interval_range[0],
                    interval_range[1],
                )
            )

        festival_meta = _field(profile, _STREAMER_SID, _STREAMER_FESTIVAL_FIELD)
        if festival_meta is not None:
            specs.append(
                _bool_switch(
                    _STREAMER_SID,
                    _STREAMER_FESTIVAL_FIELD,
                    "streamer_festival",
                    "节日效果",
                )
            )

        # ---- 3. 夜间唤醒 ----
        enable = _field(profile, _WAKEUP_SID, _WAKEUP_ENABLE_FIELD)
        if enable is not None:
            specs.append(
                _bool_switch(_WAKEUP_SID, _WAKEUP_ENABLE_FIELD, "night_wakeup", "夜间唤醒")
            )
            for field_name, key, label in (
                (_WAKEUP_START_FIELD, "night_wakeup_start", "夜间唤醒开始"),
                (_WAKEUP_END_FIELD, "night_wakeup_end", "夜间唤醒结束"),
            ):
                field_meta = _field(profile, _WAKEUP_SID, field_name)
                field_range = _range(field_meta)
                if field_meta is None or field_range is None:
                    continue
                specs.append(
                    _int_number(
                        _WAKEUP_SID,
                        field_name,
                        field_meta,
                        key,
                        label,
                        field_range[0],
                        field_range[1],
                        unit="min",
                    )
                )

        # ---- 4. 闹钟(alarmSetting,单闹钟)----
        alarm_enable = _field(profile, _ALARM_SID, _ALARM_ENABLE_FIELD)
        if alarm_enable is not None:
            specs.append(
                _bool_switch(_ALARM_SID, _ALARM_ENABLE_FIELD, "alarm_enabled", "闹钟开关")
            )
            alarm_start = _field(profile, _ALARM_SID, _ALARM_START_FIELD)
            alarm_start_range = _range(alarm_start)
            if alarm_start is not None and alarm_start_range is not None:
                specs.append(
                    _int_number(
                        _ALARM_SID,
                        _ALARM_START_FIELD,
                        alarm_start,
                        "alarm_time",
                        "闹钟时间",
                        alarm_start_range[0],
                        alarm_start_range[1],
                        unit="min",
                    )
                )
            buzzer_meta = _field(profile, _ALARM_SID, _ALARM_BUZZER_FIELD)
            buzzer_range = _range(buzzer_meta)
            if buzzer_meta is not None and buzzer_range is not None:
                specs.append(
                    _int_number(
                        _ALARM_SID,
                        _ALARM_BUZZER_FIELD,
                        buzzer_meta,
                        "alarm_buzzer",
                        "蜂鸣音量",
                        buzzer_range[0],
                        buzzer_range[1],
                    )
                )
            for field_name, key, label in (
                (_ALARM_PREWAKE_FIELD, "alarm_pre_wakeup", "提前唤醒"),
                (_ALARM_RING_FIELD, "alarm_ring", "响铃时长"),
                (_ALARM_SLEEP_FIELD, "alarm_sleeping", "贪睡间隔"),
                (_ALARM_SNOOZE_FIELD, "alarm_snooze_times", "贪睡次数"),
            ):
                field_meta = _field(profile, _ALARM_SID, field_name)
                if field_meta is None or not _enum_options(field_meta):
                    continue
                specs.append(_make_select(sid=_ALARM_SID, field=field_name, field_meta=field_meta, key=key, name=label))
            name_meta = _field(profile, _ALARM_SID, _ALARM_NAME_FIELD)
            if name_meta is not None:
                specs.append(
                    _make_text(
                        _ALARM_SID,
                        _ALARM_NAME_FIELD,
                        "alarm_name",
                        "闹钟名称",
                        max_length=_number(name_meta.get("maxLength")) or 32,
                    )
                )

        # ---- 5. 用灯统计(只读,诊断)----
        for field_name, key, label in (
            ("nightLight", "stats_night_light", "夜灯时长等级"),
            ("sleepLight", "stats_sleep_light", "伴眠时长等级"),
            ("others", "stats_others", "其他时长等级"),
        ):
            field_meta = _field(profile, _STATS_SID, field_name)
            stats_range = _range(field_meta)
            if field_meta is None or stats_range is None:
                continue
            specs.append(
                _raw_sensor_diag(_STATS_SID, field_name, key, label)
            )

        return tuple(specs)


ADAPTER = Product25WTAdapter()
