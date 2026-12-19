"""Read-only Huawei Home Storage (KX01, MemoSpace AS6020-00) adapter.

The public KX01 Profile exposes no service definitions (``services: []``).
The fields below were observed in the cloud state of a real AS6020-00:

  diskChange.diskChangeInfo[]  per-disk slot / isExist / totalSize / usedSize
  devErr.devErr / devErr.errorCode and diskChange.errorCode  fault indication

``totalSize`` and ``usedSize`` are reported in decimal MB (a 4 TB drive
reports 4000787, matching 4,000,787,030,016 bytes).  They are converted to
decimal GB for Home Assistant's data_size unit.

Only read-only storage status is exposed.  File/gallery/tunnel services,
account lists, power schedules and every write service (diskFormat,
deviceRestoreFactory, dataDel, reboot, ...) are deliberately left out because
they are private to the vendor plugin, contain personal data, or are
destructive and unverified.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_DISK_SERVICE = "diskChange"
_DISK_FIELD = "diskChangeInfo"
_ERROR_SERVICE = "devErr"
_MB_PER_GB = 1000.0


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return int(number) if number.is_integer() else number


def _disks(device: DeviceContext) -> tuple[Mapping[str, Any], ...]:
    value = device.value(_DISK_SERVICE, _DISK_FIELD)
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, Mapping))


def _disk(device: DeviceContext, slot: int) -> Mapping[str, Any] | None:
    for item in _disks(device):
        if _number(item.get("slot")) == slot:
            return item
    return None


def _disk_present(item: Mapping[str, Any] | None) -> bool:
    if item is None:
        return False
    flag = _number(item.get("isExist"))
    return flag is None or flag == 1


def _disk_total_mb(item: Mapping[str, Any] | None) -> float | None:
    if not _disk_present(item):
        return None
    total = _number(item.get("totalSize"))
    if total is None or total <= 0:
        return None
    return float(total)


def _disk_used_mb(item: Mapping[str, Any] | None) -> float | None:
    if not _disk_present(item):
        return None
    used = _number(item.get("usedSize"))
    if used is None or used < 0:
        return None
    return float(used)


def _to_gb(value_mb: float | None) -> float | None:
    if value_mb is None:
        return None
    return round(value_mb / _MB_PER_GB, 2)


def _usage_percent(used_mb: float | None, total_mb: float | None) -> float | None:
    if used_mb is None or total_mb is None or total_mb <= 0:
        return None
    return round(used_mb * 100.0 / total_mb, 1)


def _total_capacity(device: DeviceContext) -> float | None:
    totals = [
        total
        for item in _disks(device)
        if (total := _disk_total_mb(item)) is not None
    ]
    if not totals:
        return None
    return _to_gb(sum(totals))


def _total_used(device: DeviceContext) -> float | None:
    used_values = [
        used
        for item in _disks(device)
        if (used := _disk_used_mb(item)) is not None
    ]
    if not used_values:
        return None
    return _to_gb(sum(used_values))


def _total_usage(device: DeviceContext) -> float | None:
    totals = [
        total
        for item in _disks(device)
        if (total := _disk_total_mb(item)) is not None
    ]
    used_values = [
        used
        for item in _disks(device)
        if (used := _disk_used_mb(item)) is not None
    ]
    if not totals or not used_values:
        return None
    return _usage_percent(sum(used_values), sum(totals))


def _disk_capacity_state(slot: int):
    def state(device: DeviceContext) -> Mapping[str, Any]:
        return {"native_value": _to_gb(_disk_total_mb(_disk(device, slot)))}

    return state


def _disk_used_state(slot: int):
    def state(device: DeviceContext) -> Mapping[str, Any]:
        return {"native_value": _to_gb(_disk_used_mb(_disk(device, slot)))}

    return state


def _disk_usage_state(slot: int):
    def state(device: DeviceContext) -> Mapping[str, Any]:
        item = _disk(device, slot)
        return {
            "native_value": _usage_percent(
                _disk_used_mb(item),
                _disk_total_mb(item),
            )
        }

    return state


def _device_fault(device: DeviceContext) -> Mapping[str, Any]:
    codes: list[int | float] = []
    for service_id, fields in (
        (_ERROR_SERVICE, ("devErr", "errorCode")),
        (_DISK_SERVICE, ("errorCode",)),
    ):
        state = device.service_state(service_id)
        if not isinstance(state, Mapping):
            continue
        for field in fields:
            value = _number(state.get(field))
            if value is not None:
                codes.append(value)
    if not codes:
        return {"is_on": None}
    return {"is_on": any(code != 0 for code in codes)}


def _storage_sensors() -> tuple[EntitySpec, ...]:
    metadata = {
        "device_class": "data_size",
        "state_class": "measurement",
        "unit": "GB",
    }
    percent_metadata = {
        "state_class": "measurement",
        "unit": "%",
    }
    return (
        EntitySpec(
            platform="sensor",
            key="total_capacity",
            name="总容量",
            state=lambda device: {"native_value": _total_capacity(device)},
            metadata=metadata,
        ),
        EntitySpec(
            platform="sensor",
            key="used_space",
            name="已用空间",
            state=lambda device: {"native_value": _total_used(device)},
            metadata=metadata,
        ),
        EntitySpec(
            platform="sensor",
            key="storage_usage",
            name="存储使用率",
            state=lambda device: {"native_value": _total_usage(device)},
            metadata=percent_metadata,
        ),
        EntitySpec(
            platform="sensor",
            key="disk_1_capacity",
            name="硬盘 1 容量",
            state=_disk_capacity_state(0),
            metadata=metadata,
        ),
        EntitySpec(
            platform="sensor",
            key="disk_1_used_space",
            name="硬盘 1 已用空间",
            state=_disk_used_state(0),
            metadata=metadata,
        ),
        EntitySpec(
            platform="sensor",
            key="disk_1_usage",
            name="硬盘 1 使用率",
            state=_disk_usage_state(0),
            metadata=percent_metadata,
        ),
        EntitySpec(
            platform="sensor",
            key="disk_2_capacity",
            name="硬盘 2 容量",
            state=_disk_capacity_state(1),
            metadata=metadata,
        ),
        EntitySpec(
            platform="sensor",
            key="disk_2_used_space",
            name="硬盘 2 已用空间",
            state=_disk_used_state(1),
            metadata=metadata,
        ),
        EntitySpec(
            platform="sensor",
            key="disk_2_usage",
            name="硬盘 2 使用率",
            state=_disk_usage_state(1),
            metadata=percent_metadata,
        ),
        EntitySpec(
            platform="binary_sensor",
            key="device_fault",
            name="设备故障",
            state=_device_fault,
            metadata={"device_class": "problem"},
        ),
    )


class ProductKX01Adapter:
    """Huawei Home Storage (AS6020-00) read-only status entities."""

    prod_id = "KX01"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        if (context.prod_id or "").casefold() != self.prod_id.casefold():
            return ()
        if context.profile is None:
            return ()
        return _storage_sensors()


ADAPTER = ProductKX01Adapter()
