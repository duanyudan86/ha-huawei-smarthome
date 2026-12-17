"""Minimal protocol adapter for Huawei product ZG0E (华为 PLC 智能面板 OSLO-SP6).

Profile: https://smarthome-drcn.dbankcdn.com/device/guide/ZG0E/ZG0E.json
仅保留常用核心实体:
  * switch (3路):    switch1 / switch2 / switch3 物理继电器开关
  * sensor (主控):   温度 (temperature.current, °C)
  * sensor (按需):   湿度 (humidity.current, %)
  * sensor (主控):   光照度 (luminance.current, lx; 附加属性含光照等级)
  * switch (config): 温度检测开关 (temperature.on)
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext


_LUMINANCE_LEVEL_MAP: dict[int, str] = {
    1: "微光",
    2: "弱光",
    3: "正常光",
    4: "强光",
}


def _as_bool(value: Any) -> bool | None:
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
        if value == 1:
            return True
        if value == 0:
            return False
    return None


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return round(float(value), 1)
    except (TypeError, ValueError):
        return None


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _switch_on(sid: str):
    async def _action(context: DeviceContext, _data: Mapping[str, Any]) -> None:
        await context.async_send_service(sid, {"on": 1})

    return _action


def _switch_off(sid: str):
    async def _action(context: DeviceContext, _data: Mapping[str, Any]) -> None:
        await context.async_send_service(sid, {"on": 0})

    return _action


class ProductZG0EAdapter:
    """ZG0E 华为 PLC 智能面板精简适配器（3路开关 + 温湿度 + 光照传感）。"""

    prod_id = "ZG0E"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        if context.profile is None:
            return ()

        specs: list[EntitySpec] = []

        # ---- 3 路物理开关 ------------------------------------------------
        for sid, label in (
            ("switch1", "开关1"),
            ("switch2", "开关2"),
            ("switch3", "开关3"),
        ):
            if not context.has_service(sid):
                continue
            specs.append(
                EntitySpec(
                    platform="switch",
                    key=sid,
                    name=label,
                    state=lambda device, _s=sid: {
                        "is_on": _as_bool(device.value(_s, "on"))
                    },
                    actions={
                        "turn_on": _switch_on(sid),
                        "turn_off": _switch_off(sid),
                    },
                )
            )

        # ---- 面板温度传感器 (真机实际上报在 temperature.current) ---------
        if context.has_service("temperature"):
            specs.append(
                EntitySpec(
                    platform="sensor",
                    key="temperature",
                    name="温度",
                    state=lambda device: {
                        "native_value": _as_float(
                            device.value("temperature", "current")
                        )
                    },
                    metadata={
                        "device_class": "temperature",
                        "state_class": "measurement",
                        "unit": "°C",
                    },
                )
            )
            specs.append(
                EntitySpec(
                    platform="switch",
                    key="temperature_enable",
                    name="温度检测",
                    state=lambda device: {
                        "is_on": _as_bool(device.value("temperature", "on"))
                    },
                    metadata={"entity_category": "config"},
                    actions={
                        "turn_on": _switch_on("temperature"),
                        "turn_off": _switch_off("temperature"),
                    },
                )
            )

        # ---- 面板湿度传感器 (Profile 未声明, 按真机上报动态暴露) ---------
        if context.has_service("humidity"):
            specs.append(
                EntitySpec(
                    platform="sensor",
                    key="humidity",
                    name="湿度",
                    state=lambda device: {
                        "native_value": _as_float(
                            device.value("humidity", "current")
                        )
                    },
                    metadata={
                        "device_class": "humidity",
                        "state_class": "measurement",
                        "unit": "%",
                    },
                )
            )

        # ---- 面板光照度传感器 (luminance.current + level 附加属性) -------
        if context.has_service("luminance"):
            def luminance_state(device: DeviceContext) -> Mapping[str, Any]:
                level = _as_int(device.value("luminance", "level"))
                attrs = (
                    {"光照等级": _LUMINANCE_LEVEL_MAP.get(level, f"未知({level})")}
                    if level is not None
                    else None
                )
                return {
                    "native_value": _as_int(device.value("luminance", "current")),
                    "extra_state_attributes": attrs,
                }

            specs.append(
                EntitySpec(
                    platform="sensor",
                    key="illuminance",
                    name="光照度",
                    state=luminance_state,
                    metadata={
                        "device_class": "illuminance",
                        "state_class": "measurement",
                        "unit": "lx",
                    },
                )
            )

        return tuple(specs)


ADAPTER = ProductZG0EAdapter()
