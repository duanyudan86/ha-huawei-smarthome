"""Product adapter for Huawei 27W6 (BL5015R 吸顶式红外人体移动光照传感器).

Profile (27W6.json):

  status.status        enum RW  "0" 无人移动 / "1" 有人移动
  luminance.current    int  RW  0..65535  (lux, no unit declared)
  switch.on            bool     人体检测上报开关（Profile 未写 descCh）
  faultDetection.*     故障诊断

``status.status`` reports strings (``"0"`` / ``"1"``), so the parser accepts
both numeric and string flags.  ``switch.on`` has no documentation in the
Profile and the device already reports 1; it is not exposed.

Exposed: 人体移动 (motion binary sensor), 光照度 (illuminance sensor),
故障 (problem binary sensor, diagnostic).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext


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


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class Product27W6Adapter:
    """BL5015R 吸顶式红外人体移动光照传感器 (27W6)."""

    prod_id = "27W6"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        if context.profile is None:
            return ()

        entities: list[EntitySpec] = []

        if context.has_service("status"):
            entities.append(
                EntitySpec(
                    platform="binary_sensor",
                    key="motion",
                    name="人体移动",
                    state=lambda ctx: {
                        "is_on": _bool(ctx.value("status", "status"))
                    },
                    metadata={"device_class": "motion"},
                )
            )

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

        if context.has_service("faultDetection"):
            entities.append(
                EntitySpec(
                    platform="binary_sensor",
                    key="fault",
                    name="故障",
                    state=lambda ctx: {
                        "is_on": _bool(ctx.value("faultDetection", "status"))
                    },
                    metadata={
                        "device_class": "problem",
                        "entity_category": "diagnostic",
                    },
                )
            )

        return tuple(entities)


ADAPTER = Product27W6Adapter()