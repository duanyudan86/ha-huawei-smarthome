"""User-contributed protocol for Huawei product 2O30 (威仕达 卷帘 WSERD30).

产品: 威仕达卷帘 WSERD30
厂商: 威仕达
型号: WSERD30-T-1.5/35 (deviceTypeId 04D, 卷帘)

本适配器遵循项目规范：单品协议行为全部硬编码在本文件内，不跨产品复用。

=====================================================================
Profile 服务一览（含未映射项）
=====================================================================
  opener.current         int  R  0~100 %   当前开合度   -> cover current_position
  opener.target          int  RW 0~100 %   目标开合度   -> cover set_position
  action.action          enum RW 2=暂停 1=上升 0=下降 -> cover open / close / stop

  changeDirection.action enum RW 0=正转 1=反转       不映射，见下方说明
  netInfo.*              R     Wi-Fi 诊断            本机未上报（空对象），不建实体
  update.*               OTA   固件升级             不映射（运维字段，无用户价值）
  timer / delay / timeZone / ctlCapability           本机存在但非控制面，不映射

=====================================================================
为什么不映射 changeDirection
=====================================================================
`changeDirection.action` 的枚举是 ``0=正转 / 1=反转``，attrName 为“设备转向”，
Profile 里没有对应的状态回报字段（该服务只有 action 一个特征、且本机从未上报），
无法确认写入是“执行一次换向”还是“设置为反转”。按失败关闭原则不暴露为实体，
避免用户误改电机方向。若真机证明有稳定的回读语义，可再补 switch。

=====================================================================
开合度方向（真机验证，两个字段方向相反）
=====================================================================
``opener.current`` 是**覆盖度/关闭度**：``0 = 卷起到位（全开）``、
``100 = 放到底（全关）``。真机验证：``action=1（上升）`` 会让它变小，
``action=0（下降）`` 会让它变大。

``opener.target`` 是**打开度**（与 current 相反）：写入 ``100`` 开到全开
（current → 0），写入 ``0`` 关到全关（current → 100）。真机双向已验证：

    target=100 -> current=0   （全开）
    target=0   -> current=100 （全关）

因此 Home Assistant 的 ``current_position`` 取 ``100 - opener.current``
（HA 的 position 越大 = 越开），``set_position`` 直接把 position 当作
target 下发，不做反向换算。``_POSITION_REVERSED`` 保留为兜底开关：
若某些电机方向相反，置 True 即可整体翻转。

``action.action``：``1 = 上升``（打开，HA open）、``0 = 下降``（关闭，HA close）、
``2 = 暂停``（HA stop）。

额外提供三个按钮，对应常用位（不改变 0-100 原始刻度）：
  ``全遮光（8%）``：叶片闭合、真正的全黑，比“关到底”更暗
  ``半遮光（0%）``：布面放下但叶片敞开
  ``全开（100%）``：整幅卷起

"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_POS_MIN = 0
_POS_MAX = 100
_POSITION_REVERSED = False

_ACTION_DOWN = 0
_ACTION_UP = 1
_ACTION_STOP = 2

# 布艺百叶帘的两个常用位（按“打开度”计，和 HA position 同向）
#   0%  = 全关：布面放下但叶片敞开 -> 半遮光
#   8%  = 叶片闭合     -> 全遮光
_BLACKOUT_OPENING = 8
_SEMI_OPENING = 0


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None if value is None else int(value)
    if isinstance(value, str):
        try:
            return int(round(float(value.strip())))
        except (TypeError, ValueError):
            return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _field(
    context: DeviceContext, sid: str, characteristic: str
) -> Mapping[str, Any] | None:
    """Return one characteristic definition from the device Profile."""
    profile = context.profile
    if not isinstance(profile, Mapping):
        return None
    services = profile.get("services")
    if not isinstance(services, list):
        return None
    for service in services:
        if not isinstance(service, Mapping) or service.get("serviceId") != sid:
            continue
        for item in service.get("characteristics", ()):
            if isinstance(item, Mapping) and (
                item.get("characteristicName") == characteristic
            ):
                return item
    return None


def _clamp_position(value: Any) -> int | None:
    position = _as_int(value)
    if position is None:
        return None
    return min(max(position, _POS_MIN), _POS_MAX)


class Product2O30Adapter:
    """Keep all 2O30 entity and command choices in this file."""

    prod_id = "2O30"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        if context.profile is None:
            return ()
        if not context.has_service("opener"):
            return ()

        def cover_state(device: DeviceContext) -> Mapping[str, Any]:
            coverage = _clamp_position(device.value("opener", "current"))
            if coverage is None:
                # 拿不到位置时返回 None，不要猜“关着”。
                return {"current_position": None, "is_closed": None}
            # opener.current 是覆盖度（100=全关），HA position 用打开度。
            position = coverage if _POSITION_REVERSED else _POS_MAX - coverage
            return {
                "current_position": position,
                "is_closed": position == _POS_MIN,
            }

        async def open_cover(
            device: DeviceContext, _data: Mapping[str, Any]
        ) -> None:
            await device.async_send_service("action", {"action": _ACTION_UP})

        async def close_cover(
            device: DeviceContext, _data: Mapping[str, Any]
        ) -> None:
            await device.async_send_service("action", {"action": _ACTION_DOWN})

        async def stop_cover(
            device: DeviceContext, _data: Mapping[str, Any]
        ) -> None:
            await device.async_send_service("action", {"action": _ACTION_STOP})

        async def set_position(
            device: DeviceContext, data: Mapping[str, Any]
        ) -> None:
            position = _clamp_position(data.get("position"))
            if position is None:
                raise ValueError("position is required")
            # opener.target 是打开度，与 HA position 同向。
            target = (
                _POS_MAX - position if _POSITION_REVERSED else position
            )
            await device.async_send_service("opener", {"target": target})

        actions: dict[str, Any] = {"set_position": set_position}
        action_field = _field(context, "action", "action")
        if context.has_service("action") and action_field is not None:
            actions["open"] = open_cover
            actions["close"] = close_cover
            actions["stop"] = stop_cover

        entities: list[EntitySpec] = [
            EntitySpec(
                platform="cover",
                key="roller_blind",
                name=None,
                state=cover_state,
                metadata={"device_class": "shutter"},
                actions=actions,
            )
        ]

        # 布艺百叶帘的两个常用位：比拖滑块好按，也不改变 0-100 的原始刻度。
        async def _goto(device: DeviceContext, opening: int) -> None:
            target = _POS_MAX - opening if _POSITION_REVERSED else opening
            await device.async_send_service("opener", {"target": target})

        def _preset(opening: int):
            async def press(device: DeviceContext, _data: Mapping[str, Any]) -> None:
                await _goto(device, opening)

            return press

        if context.has_service("opener"):
            entities.append(
                EntitySpec(
                    platform="button",
                    key="blackout",
                    name=f"全遮光（{_BLACKOUT_OPENING}%）",
                    state=lambda _device: {},
                    actions={"press": _preset(_BLACKOUT_OPENING)},
                )
            )
            entities.append(
                EntitySpec(
                    platform="button",
                    key="semi_blackout",
                    name=f"半遮光（{_SEMI_OPENING}%）",
                    state=lambda _device: {},
                    actions={"press": _preset(_SEMI_OPENING)},
                )
            )
            entities.append(
                EntitySpec(
                    platform="button",
                    key="full_open",
                    name=f"全开（{_POS_MAX}%）",
                    state=lambda _device: {},
                    actions={"press": _preset(_POS_MAX)},
                )
            )

        return tuple(entities)


ADAPTER = Product2O30Adapter()
