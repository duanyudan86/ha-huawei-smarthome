"""Product adapter for Huawei 2QB1 (ZTEM01 正泰智能计量器 / 电表).

The Profile models the meter as a set of parallel arrays in one ``electric``
service; the live unit reports 18 slots (12 configured circuits):

  electric.circuitName1   array[object]  每路名称（长度 18）
  electric.realTimeWattage array[object] 每路实时功率 W
  electric.realTimeCurrentA/B/C          每路三相电流 A
  electric.realTimeVoltageA/B/C          每路三相电压 V
  electric.showElectricity1              每路累计电量 kWh
  totalElectricity.totalElectricity1     每路累计电量（备用来源）

Slot 0 is the whole-house total ("总功率" / cumulative kWh).  This unit is
single-phase (B/C are all zero), so only phase A is surfaced and the B/C
arrays are ignored.

Exposed entities:

* 总功率 / 总电压 / 总电流 / 总电量 from slot 0.
* one 功率 + one 电量 sensor per configured circuit (name taken from
  ``circuitName1`` at entity creation time; empty slots are skipped).

Circuit names are read when the entities are created, so renaming a circuit
in the Huawei app later keeps the previous HA entity name — only the values
follow the slot.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_ELECTRIC = "electric"
_ENERGY = "totalElectricity"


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


def _array(device: DeviceContext, sid: str, field: str) -> list[Any]:
    value = device.value(sid, field)
    return list(value) if isinstance(value, (list, tuple)) else []


def _item(device: DeviceContext, sid: str, field: str, index: int) -> float | None:
    values = _array(device, sid, field)
    if index >= len(values):
        return None
    return _number(values[index])


def _slot_state(
    sid: str,
    field: str,
    index: int,
    *,
    scale: float = 1.0,
):
    def state(device: DeviceContext) -> Mapping[str, Any]:
        value = _item(device, sid, field, index)
        return {
            "native_value": None if value is None else round(value / scale, 3)
        }

    return state


def _entity(
    key: str,
    name: str,
    sid: str,
    field: str,
    index: int,
    *,
    unit: str,
    device_class: str,
    state_class: str,
    scale: float = 1.0,
    category: str | None = None,
) -> EntitySpec:
    metadata: dict[str, Any] = {
        "unit": unit,
        "device_class": device_class,
        "state_class": state_class,
    }
    if category is not None:
        metadata["entity_category"] = category
    return EntitySpec(
        platform="sensor",
        key=key,
        name=name,
        state=_slot_state(sid, field, index, scale=scale),
        metadata=metadata,
    )


def _circuit_names(device: DeviceContext) -> list[str]:
    raw = _array(device, _ELECTRIC, "circuitName1")
    return [str(value).strip() if value is not None else "" for value in raw]


class Product2QB1Adapter:
    """ZTEM01 正泰智能计量器 (2QB1)."""

    prod_id = "2QB1"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        profile = context.profile
        if profile is None or not context.has_service(_ELECTRIC):
            return ()

        entities: list[EntitySpec] = [
            _entity(
                "total_power",
                "总功率",
                _ELECTRIC,
                "realTimeWattage",
                0,
                unit="W",
                device_class="power",
                state_class="measurement",
            ),
            _entity(
                "voltage",
                "电压",
                _ELECTRIC,
                "realTimeVoltageA",
                0,
                unit="V",
                device_class="voltage",
                state_class="measurement",
            ),
            _entity(
                "current",
                "电流",
                _ELECTRIC,
                "realTimeCurrentA",
                0,
                unit="A",
                device_class="current",
                state_class="measurement",
            ),
            _entity(
                "total_energy",
                "总电量",
                _ELECTRIC,
                "showElectricity1",
                0,
                unit="kWh",
                device_class="energy",
                state_class="total_increasing",
            ),
        ]

        # Per-circuit sensors.  Slot 0 is the total and is handled above;
        # empty-name slots are unconfigured breakers.
        names = _circuit_names(context)
        for index in range(1, len(names)):
            name = names[index]
            if not name:
                continue
            entities.append(
                _entity(
                    f"circuit_{index + 1}_power",
                    f"{name} 功率",
                    _ELECTRIC,
                    "realTimeWattage",
                    index,
                    unit="W",
                    device_class="power",
                    state_class="measurement",
                )
            )
            entities.append(
                _entity(
                    f"circuit_{index + 1}_energy",
                    f"{name} 电量",
                    _ELECTRIC,
                    "showElectricity1",
                    index,
                    unit="kWh",
                    device_class="energy",
                    state_class="total_increasing",
                )
            )
        return tuple(entities)


ADAPTER = Product2QB1Adapter()