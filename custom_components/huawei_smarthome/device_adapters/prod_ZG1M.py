"""Product adapter for Huawei ZG1M (BER-SE0X AI辅助康养传感器).

设备类型: AI 辅助康养传感器 (A14)，毫米波雷达 + 人体/跌倒/睡眠/呼吸检测。

Profile 说明:
    云端公开 Profile (ZG1M.json) 是精简版，只声明了 luminance / switch /
    backlight / devLocation / basicFence / userFence1..6 / basicFenceEvent /
    faultDetection 等；真机实际还上报 stayDetection、fallDetection、
    fallingBedDetection、outBedDetection、sleepHealth*、breatheHealth* 等
    康养服务（service_states 里可见）。和 ZG0I 一样，以**运行时服务表**
    为准：只有设备真的上报了某个服务，才为它建实体。

暴露的实体:
    binary_sensor 有人          <- basicFenceEvent.existent（occupancy）
    sensor        光照度        <- luminance.current (lx)
    sensor        光照等级      <- luminance.level（Profile 枚举 1..6）
    binary_sensor 故障告警      <- fault.status（problem，诊断）
    sensor        故障码        <- fault.code（诊断）

    开关（可写，均按 0/1 下发）:
      跌倒检测        <- fallDetection.fallDetectionSwitch
      坠床检测        <- fallingBedDetection.fallBedDetSwitch
      离床检测        <- outBedDetection.outBedDetSwitch
      有人停留检测    <- stayDetection.stayDetSwitch
      睡眠检测        <- sleepHealthDetPara.sleepHealthDetSwitch
      呼吸检测        <- breatheHealthDet.breatheHealthDetSW
      夜间指示灯      <- backlight.on

    只读参数（诊断）:
      跌倒告警阈值    <- fallDetection.fallDetAlmThr
      坠床告警阈值    <- fallingBedDetection.fallBedDetAlmThr
      有人停留超时    <- stayDetection.stayTimeoutThr
      呼吸异常阈值    <- breatheAbnormalDet.breatheAbnormalThr
      睡眠提醒时间    <- sleepHealthDetPara.sleepReminderTime
      睡眠状态        <- sleepHealthDetSta.sleepStatus（127 = 未上报 → 未知）
      离床状态        <- outBedDetection.outBedDetStatus（127 = 未上报 → 未知）

故意不暴露:
    阈值类不做成可写 number：这些康养服务不在公开 Profile 里，没有权威的
    min/max/step，凭空给范围比不给更危险（写超范围可能被云端拒绝或变成
    无意义配置）。设备/固件一旦给出 Profile，改成 number 只是几行的事。
    围栏(basicFence/userFence*) / devLocation / 雷达坐标：属于厂商 App 的
    空间标定流程，HA 里没有意义。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_UNREPORTED = 127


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


def _flag_switch(sid: str, field: str, key: str, name: str) -> EntitySpec:
    async def turn_on(context: DeviceContext, _data: Mapping[str, Any]) -> None:
        await context.async_send_service(sid, {field: 1})

    async def turn_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
        await context.async_send_service(sid, {field: 0})

    return EntitySpec(
        platform="switch",
        key=key,
        name=name,
        state=lambda ctx, _s=sid, _f=field: {
            "is_on": _bool(ctx.value(_s, _f))
        },
        metadata={"entity_category": "config"},
        actions={"turn_on": turn_on, "turn_off": turn_off},
    )


def _enum_label(
    profile: Mapping[str, Any] | None,
    sid: str,
    field: str,
    value: Any,
) -> str | None:
    """Map a reported enum value onto its Profile descCh label."""

    schema = _field(profile, sid, field)
    if schema is None:
        return None
    number = _number(value)
    key = str(int(number)) if number is not None else str(value)
    for option in schema.get("enumList", ()) or ():
        if not isinstance(option, Mapping):
            continue
        if str(option.get("enumVal")) == key:
            return str(option.get("descCh") or option.get("enumVal"))
    return None


def _diagnostic_sensor(
    sid: str,
    field: str,
    key: str,
    name: str,
    *,
    profile: Mapping[str, Any] | None = None,
    enum: bool = False,
    unreported_is_none: bool = False,
) -> EntitySpec:
    def state(context: DeviceContext) -> Mapping[str, Any]:
        raw = context.value(sid, field)
        if unreported_is_none and _number(raw) == _UNREPORTED:
            return {"native_value": None}
        if enum:
            return {"native_value": _enum_label(profile, sid, field, raw)}
        value = _number(raw)
        if value is None and isinstance(raw, str):
            return {"native_value": raw or None}
        return {
            "native_value": None if value is None else int(value)
            if float(value).is_integer()
            else value
        }

    return EntitySpec(
        platform="sensor",
        key=key,
        name=name,
        state=state,
        metadata={"entity_category": "diagnostic"},
    )


class ProductZG1MAdapter:
    """BER-SE0X AI 辅助康养传感器 (ZG1M)."""

    prod_id = "ZG1M"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        profile = context.profile
        entities: list[EntitySpec] = []

        # --- 有人 / 无人 ---------------------------------------------------
        if context.has_service("basicFenceEvent"):
            entities.append(
                EntitySpec(
                    platform="binary_sensor",
                    key="occupied",
                    name="有人",
                    state=lambda ctx: {
                        "is_on": _bool(ctx.value("basicFenceEvent", "existent"))
                    },
                    metadata={"device_class": "occupancy"},
                )
            )

        # --- 光照 -----------------------------------------------------------
        if context.has_service("luminance"):
            entities.append(
                EntitySpec(
                    platform="sensor",
                    key="illuminance",
                    name="光照度",
                    state=lambda ctx: {
                        "native_value": _number(ctx.value("luminance", "current"))
                    },
                    metadata={
                        "device_class": "illuminance",
                        "state_class": "measurement",
                        "unit": "lx",
                    },
                )
            )
            if _field(profile, "luminance", "level") is not None:
                entities.append(
                    EntitySpec(
                        platform="sensor",
                        key="illuminance_level",
                        name="光照等级",
                        state=lambda ctx: {
                            "native_value": _enum_label(
                                profile, "luminance", "level",
                                ctx.value("luminance", "level"),
                            )
                        },
                        metadata={"entity_category": "diagnostic"},
                    )
                )

        # --- 故障 -----------------------------------------------------------
        if context.has_service("fault"):
            entities.append(
                EntitySpec(
                    platform="binary_sensor",
                    key="fault",
                    name="故障告警",
                    state=lambda ctx: {
                        "is_on": _bool(ctx.value("fault", "status"))
                    },
                    metadata={
                        "device_class": "problem",
                        "entity_category": "diagnostic",
                    },
                )
            )
            entities.append(
                _diagnostic_sensor("fault", "code", "fault_code", "故障码")
            )

        # --- 开关（可写 0/1）------------------------------------------------
        for sid, field, key, name in (
            ("fallDetection", "fallDetectionSwitch", "fall_detection", "跌倒检测"),
            ("fallingBedDetection", "fallBedDetSwitch", "falling_bed", "坠床检测"),
            ("outBedDetection", "outBedDetSwitch", "out_bed", "离床检测"),
            ("stayDetection", "stayDetSwitch", "stay_detection", "有人停留检测"),
            ("sleepHealthDetPara", "sleepHealthDetSwitch", "sleep_detection", "睡眠检测"),
            ("breatheHealthDet", "breatheHealthDetSW", "breathe_detection", "呼吸检测"),
            ("backlight", "on", "night_light", "夜间指示灯"),
        ):
            if context.has_service(sid):
                entities.append(_flag_switch(sid, field, key, name))

        # --- 只读参数（诊断）------------------------------------------------
        for sid, field, key, name in (
            ("fallDetection", "fallDetAlmThr", "fall_threshold", "跌倒告警阈值"),
            ("fallingBedDetection", "fallBedDetAlmThr", "falling_bed_threshold", "坠床告警阈值"),
            ("stayDetection", "stayTimeoutThr", "stay_timeout", "有人停留超时"),
            ("breatheAbnormalDet", "breatheAbnormalThr", "breathe_threshold", "呼吸异常阈值"),
            ("sleepHealthDetPara", "sleepReminderTime", "sleep_reminder_time", "睡眠提醒时间"),
            ("sleepHealthDetSta", "sleepStatus", "sleep_status", "睡眠状态"),
            ("outBedDetection", "outBedDetStatus", "out_bed_status", "离床状态"),
        ):
            if context.has_service(sid):
                entities.append(
                    _diagnostic_sensor(
                        sid,
                        field,
                        key,
                        name,
                        unreported_is_none=sid in {
                            "sleepHealthDetSta",
                            "outBedDetection",
                        },
                    )
                )

        return tuple(entities)


ADAPTER = ProductZG1MAdapter()