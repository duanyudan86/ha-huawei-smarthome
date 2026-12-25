"""User-contributed protocol for Huawei product A33C (方太油烟机 CXW-358-Z8T).

设备类型: 油烟机 (Kitchen Ventilator), 方太 CXW-358-Z8T
核心服务:
   switch.on            bool RW    电源 (1=开, 0=关)
   lightSwitch.on       bool RW    照明 (1=开灯, 0=关灯)
   gear.gear            enum RW    档位 (0=关闭/待机, 1=弱档, 2=强档, 3=自动档)
   DelayTime.DelayTime  enum RW    延时关机 (0=关闭, 1..9=分钟)
   GestureState         bool RW    手势感应
   AirHouseMode         bool RW    空气管家
   airQuality           enum R     工作状态 (204=待机)
   netInfo.*            R          网络诊断 (字段名为小写)

暴露 12 个实体: 4 switch + 2 select + 6 sensor
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_GEAR_OPTIONS = ["关闭", "弱档", "强档", "自动档"]
_GEAR_TO_VAL = {name: i for i, name in enumerate(_GEAR_OPTIONS)}

_DELAY_OPTIONS = ["关闭", *(f"{i}分钟" for i in range(1, 10))]
_DELAY_TO_VAL = {name: i for i, name in enumerate(_DELAY_OPTIONS)}

_WORK_STATUS = {
    0: "空气优良",
    1: "空气较差换气",
    3: "空气差换气",
    100: "空气检测中",
    200: "弱档",
    201: "强档",
    202: "自动档",
    203: "延时关机中",
    204: "待机",
}

_WIFI_LEVEL = {
    20: "0格信号",
    40: "1格信号",
    60: "2格信号",
    80: "3格信号",
    100: "4格信号",
}


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().casefold()
        if text in {"1", "true", "on"}:
            return True
        if text in {"0", "false", "off"}:
            return False
    return None


def _as_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            return int(float(value.strip()))
        except ValueError:
            return None
    return None


async def _send(context: DeviceContext, sid: str, field: str, value: int) -> None:
    await context.async_send_service(sid, {field: value})


def _switch_actions(sid: str, field: str) -> Mapping[str, Any]:
    async def _turn_on(context: DeviceContext, _data: Mapping[str, Any]) -> None:
        await _send(context, sid, field, 1)

    async def _turn_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
        await _send(context, sid, field, 0)

    return {"turn_on": _turn_on, "turn_off": _turn_off}


def _select_actions(
    sid: str,
    field: str,
    mapping: Mapping[str, int],
) -> Mapping[str, Any]:
    async def _select_option(context: DeviceContext, data: Mapping[str, Any]) -> None:
        option = str(data.get("option", ""))
        if option not in mapping:
            raise ValueError(f"unsupported option: {option}")
        await _send(context, sid, field, mapping[option])

    return {"select_option": _select_option}


async def _gear_select_option(context: DeviceContext, data: Mapping[str, Any]) -> None:
    option = str(data.get("option", ""))
    if option not in _GEAR_TO_VAL:
        raise ValueError(f"unsupported option: {option}")
    # 官方 gear.gear 枚举仅 1/2/3；0 是设备关机后的待机上报值，不可写入。
    # 选择「关闭」等价于关电源，设备随后上报 gear=0，档位显示「关闭」。
    if option == "关闭":
        await _send(context, "switch", "on", 0)
    else:
        await _send(context, "gear", "gear", _GEAR_TO_VAL[option])


class ProductA33CAdapter:
    """A33C 油烟机: 电源/照明/手势/空气管家/档位/延时/工作状态/网络诊断。"""

    prod_id = "A33C"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        if context.profile is None or not context.has_service("switch"):
            return ()

        def bool_state(sid: str, field: str):
            return lambda device: {"is_on": _as_bool(device.value(sid, field))}

        def gear_state(device: DeviceContext) -> Mapping[str, Any]:
            val = _as_int(device.value("gear", "gear"))
            return {
                "current_option": _GEAR_OPTIONS[val]
                if val is not None and 0 <= val < len(_GEAR_OPTIONS)
                else _GEAR_OPTIONS[0]
            }

        def delay_state(device: DeviceContext) -> Mapping[str, Any]:
            val = _as_int(device.value("DelayTime", "DelayTime"))
            return {
                "current_option": _DELAY_OPTIONS[val]
                if val is not None and 0 <= val < len(_DELAY_OPTIONS)
                else _DELAY_OPTIONS[0]
            }

        def work_status(device: DeviceContext) -> Mapping[str, Any]:
            val = _as_int(device.value("airQuality", "airQuality"))
            return {"native_value": _WORK_STATUS.get(val)}

        def wifi_level(device: DeviceContext) -> Mapping[str, Any]:
            val = _as_int(device.value("netInfo", "intensity"))
            return {"native_value": _WIFI_LEVEL.get(val)}

        def net_field(field: str):
            return lambda device: {"native_value": device.value("netInfo", field)}

        diagnostic = {"entity_category": "diagnostic"}

        specs: list[EntitySpec] = [
            EntitySpec(
                platform="switch",
                key="power",
                name="电源",
                state=bool_state("switch", "on"),
                actions=_switch_actions("switch", "on"),
            ),
            EntitySpec(
                platform="switch",
                key="light",
                name="照明灯",
                state=bool_state("lightSwitch", "on"),
                actions=_switch_actions("lightSwitch", "on"),
            ),
            EntitySpec(
                platform="switch",
                key="gesture",
                name="手势感应",
                state=bool_state("GestureState", "GestureState"),
                actions=_switch_actions("GestureState", "GestureState"),
            ),
            EntitySpec(
                platform="switch",
                key="air_house",
                name="空气管家",
                state=bool_state("AirHouseMode", "AirHouseMode"),
                actions=_switch_actions("AirHouseMode", "AirHouseMode"),
            ),
            EntitySpec(
                platform="select",
                key="gear",
                name="档位",
                state=gear_state,
                metadata={"options": _GEAR_OPTIONS},
                actions={"select_option": _gear_select_option},
            ),
            EntitySpec(
                platform="select",
                key="delay_time",
                name="延时关机",
                state=delay_state,
                metadata={"options": _DELAY_OPTIONS},
                actions=_select_actions("DelayTime", "DelayTime", _DELAY_TO_VAL),
            ),
            EntitySpec(
                platform="sensor",
                key="work_status",
                name="工作状态",
                state=work_status,
            ),
            EntitySpec(
                platform="sensor",
                key="wifi_level",
                name="信号等级",
                state=wifi_level,
                metadata=diagnostic,
            ),
            EntitySpec(
                platform="sensor",
                key="wifi_rssi",
                name="信号强度",
                state=net_field("rssi"),
                metadata={**diagnostic, "unit": "dBm"},
            ),
            EntitySpec(
                platform="sensor",
                key="wifi_ssid",
                name="Wi-Fi 名称",
                state=net_field("ssid"),
                metadata=diagnostic,
            ),
            EntitySpec(
                platform="sensor",
                key="wifi_ip",
                name="IP 地址",
                state=net_field("ip"),
                metadata=diagnostic,
            ),
            EntitySpec(
                platform="sensor",
                key="wifi_bssid",
                name="BSSID",
                state=net_field("bssid"),
                metadata=diagnostic,
            ),
        ]
        return tuple(specs)


ADAPTER = ProductA33CAdapter()
