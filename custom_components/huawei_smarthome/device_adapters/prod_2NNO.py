"""Product adapter for Huawei 2NNO (NEW3-W53100D. 正泰智能五孔插座).

Profile (2NNO.json) carries the units in ``descCh``:

  switch.on               bool RW
  power.current           int R  W      当前功率
  power.load              int R  %      负载百分比
  electric.current        int R  mA     实时电流  -> A (÷1000)
  electric.voltage        int R  V      实时电压
  electric.totalConsum    int R  kWh    总用电量
  indicator.on            bool RW       指示灯
  memorySwitch.status     enum RW  0 关 / 1 开 / 2 保持上次状态  断电记忆
  faultDetection.status   enum R   0 正常 / 1 异常
  faultDetection.code     enum R   0 正常 / 100 过载 / 101 过欠压 / 102 过温

Exposed: 电源 switch, 功率/电压/电流/总电量 sensors, 指示灯 (config),
断电记忆 (config select), 故障 (problem binary) + 故障码 (diagnostic).

A hair dryer plugged into this socket draws clearly more than the 35 mA
standby reading, so the milliampere → ampere conversion is the only sane
reading of ``electric.current``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_MEMORY_OPTIONS = ("关", "开", "保持上次状态")
_MEMORY_VALUES = (0, 1, 2)
_FAULT_CODES = {0: "正常", 100: "过载警告", 101: "过欠压警告", 102: "过温警告"}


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


async def _turn_on(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 1})


async def _turn_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 0})


async def _select_memory(context: DeviceContext, data: Mapping[str, Any]) -> None:
    option = data.get("option")
    if option not in _MEMORY_OPTIONS:
        raise ValueError(f"unknown memory option: {option}")
    await context.async_send_service(
        "memorySwitch",
        {"status": _MEMORY_VALUES[_MEMORY_OPTIONS.index(option)]},
    )


def _sensor(
    key: str,
    name: str,
    sid: str,
    field: str,
    *,
    unit: str | None,
    device_class: str | None,
    state_class: str | None = None,
    scale: float = 1.0,
    category: str | None = None,
) -> EntitySpec:
    metadata: dict[str, Any] = {}
    if unit is not None:
        metadata["unit"] = unit
    if device_class is not None:
        metadata["device_class"] = device_class
    if state_class is not None:
        metadata["state_class"] = state_class
    if category is not None:
        metadata["entity_category"] = category

    return EntitySpec(
        platform="sensor",
        key=key,
        name=name,
        state=lambda ctx, _s=sid, _f=field, _sc=scale: {
            "native_value": (
                None
                if _number(ctx.value(_s, _f)) is None
                else round(_number(ctx.value(_s, _f)) / _sc, 3)
            )
        },
        metadata=metadata,
    )


class Product2NNOAdapter:
    """正泰智能五孔插座 NEW3-W53100D. (2NNO)."""

    prod_id = "2NNO"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        profile = context.profile
        if profile is None or not context.has_service("switch"):
            return ()

        entities: list[EntitySpec] = [
            EntitySpec(
                platform="switch",
                key="switch",
                name="电源",
                state=lambda ctx: {"is_on": _bool(ctx.value("switch", "on"))},
                actions={"turn_on": _turn_on, "turn_off": _turn_off},
            )
        ]

        if context.has_service("power"):
            entities.append(
                _sensor(
                    "power",
                    "功率",
                    "power",
                    "current",
                    unit="W",
                    device_class="power",
                    state_class="measurement",
                )
            )

        if context.has_service("electric"):
            if _field(profile, "electric", "voltage") is not None:
                entities.append(
                    _sensor(
                        "voltage",
                        "电压",
                        "electric",
                        "voltage",
                        unit="V",
                        device_class="voltage",
                        state_class="measurement",
                    )
                )
            if _field(profile, "electric", "current") is not None:
                entities.append(
                    _sensor(
                        "current",
                        "电流",
                        "electric",
                        "current",
                        unit="A",
                        device_class="current",
                        state_class="measurement",
                        scale=1000.0,
                    )
                )
            if _field(profile, "electric", "totalConsum") is not None:
                entities.append(
                    _sensor(
                        "energy",
                        "总电量",
                        "electric",
                        "totalConsum",
                        unit="kWh",
                        device_class="energy",
                        state_class="total_increasing",
                    )
                )

        if context.has_service("indicator") and _field(
            profile, "indicator", "on"
        ) is not None:

            async def indicator_on(
                ctx: DeviceContext, _data: Mapping[str, Any]
            ) -> None:
                await ctx.async_send_service("indicator", {"on": 1})

            async def indicator_off(
                ctx: DeviceContext, _data: Mapping[str, Any]
            ) -> None:
                await ctx.async_send_service("indicator", {"on": 0})

            entities.append(
                EntitySpec(
                    platform="switch",
                    key="indicator",
                    name="指示灯",
                    state=lambda ctx: {
                        "is_on": _bool(ctx.value("indicator", "on"))
                    },
                    metadata={"entity_category": "config"},
                    actions={
                        "turn_on": indicator_on,
                        "turn_off": indicator_off,
                    },
                )
            )

        if context.has_service("memorySwitch") and _field(
            profile, "memorySwitch", "status"
        ) is not None:

            def memory_state(device: DeviceContext) -> Mapping[str, Any]:
                value = _int(device.value("memorySwitch", "status"))
                return {
                    "current_option": (
                        _MEMORY_OPTIONS[value] if value in _MEMORY_VALUES else None
                    )
                }

            entities.append(
                EntitySpec(
                    platform="select",
                    key="memory",
                    name="断电记忆",
                    state=memory_state,
                    metadata={
                        "options": list(_MEMORY_OPTIONS),
                        "entity_category": "config",
                    },
                    actions={"select_option": _select_memory},
                )
            )

        if context.has_service("faultDetection"):
            if _field(profile, "faultDetection", "status") is not None:
                entities.append(
                    EntitySpec(
                        platform="binary_sensor",
                        key="fault",
                        name="故障",
                        state=lambda ctx: {
                            "is_on": _bool(ctx.value("faultDetection", "status"))
                        },
                        metadata={"device_class": "problem"},
                    )
                )
            if _field(profile, "faultDetection", "code") is not None:
                entities.append(
                    EntitySpec(
                        platform="sensor",
                        key="fault_code",
                        name="故障码",
                        state=lambda ctx: {
                            "native_value": _FAULT_CODES.get(
                                _int(ctx.value("faultDetection", "code"))
                            )
                        },
                        metadata={"entity_category": "diagnostic"},
                    )
                )

        return tuple(entities)


ADAPTER = Product2NNOAdapter()