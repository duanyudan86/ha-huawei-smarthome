"""Product adapter for Huawei 2CQ8 (BL5008R 吸顶式温湿度传感器).

Profile (2CQ8.json):

  temperature.current  int  R  min -100  max 700  unit ℃
  humidity.current     int  R  min 0     max 100  unit ℃  (Profile typo)

The temperature is reported in tenths of a degree: the live units report
``206`` and ``199``, and the Profile range only makes sense as
-10.0..70.0 °C.  Humidity is a plain percentage (``82`` = 82 %RH).

The device also reports ``tempReportSetting`` / ``humidityReportSetting``
（上报间隔与阈值）and ``switch.on``; those are vendor-side sampling knobs and
are left out until their semantics are verified on the device.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_TEMPERATURE_SCALE = 10.0


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class Product2CQ8Adapter:
    """BL5008R 吸顶式温湿度传感器 (2CQ8)."""

    prod_id = "2CQ8"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        if context.profile is None:
            return ()

        entities: list[EntitySpec] = []

        if context.has_service("temperature"):

            def temperature_state(device: DeviceContext) -> Mapping[str, Any]:
                value = _number(device.value("temperature", "current"))
                return {
                    "native_value": (
                        None if value is None else round(value / _TEMPERATURE_SCALE, 1)
                    )
                }

            entities.append(
                EntitySpec(
                    platform="sensor",
                    key="temperature",
                    name="温度",
                    state=temperature_state,
                    metadata={
                        "device_class": "temperature",
                        "state_class": "measurement",
                        "unit": "°C",
                    },
                )
            )

        if context.has_service("humidity"):

            def humidity_state(device: DeviceContext) -> Mapping[str, Any]:
                return {
                    "native_value": _number(device.value("humidity", "current"))
                }

            entities.append(
                EntitySpec(
                    platform="sensor",
                    key="humidity",
                    name="湿度",
                    state=humidity_state,
                    metadata={
                        "device_class": "humidity",
                        "state_class": "measurement",
                        "unit": "%",
                    },
                )
            )

        return tuple(entities)


ADAPTER = Product2CQ8Adapter()