"""Read-only state adapter for HUAWEI WiFi Q7 satellite routers (华为凌霄子母路由 Q7 网线版 子路由, K1G3).

Profile: https://smarthome-drcn.dbankcdn.com/device/guide/K1G3/K1G3.json
**该 Profile 无 services 定义**(路由器类产品的华为云通病)。本适配器映射子路由
设备自身云端推送的 service_states(21 个 sid,其中非空仅 6 个)。

与主路由(K1G2)适配器的分工:IP/信道利用率/挂载设备数等运行数据只在主路由
gwList 推送(集成 context 为设备本位,跨设备不可读),已由主路由设备页覆盖;
本适配器只出**子路由自身视角**的配置与固件回显,全部只读。

实体划分(每台子路由各一套,设备本位):
  * sensor          WiFi BSSID      -> stsSession.BSSID (即子路由自身 MAC)
  * sensor 诊断     WiFi SSID       -> stsSession.SSID
  * sensor 诊断     固件版本        -> update.version
  * sensor 诊断     工作模式        -> routerConfig.workMode (主 0/子 1,疑 0=路由 1=桥接,官方未确认)
  * sensor 诊断     功率模式        -> routerConfig.powerMode
  * sensor 诊断     2.4G 带宽       -> routerConfig.bandwidth2g
  * sensor 诊断     5G 带宽         -> routerConfig.bandwidth5g
  * sensor 诊断     信道计划模式    -> routerConfig.networkChannelMode
  * binary_sensor 诊断 IPv6 开关   -> routerConfig.ipv6Switch
  * binary_sensor 诊断 双频合一    -> routerConfig.dualbandSwitch

不做:router.sid 的 UserInfo/Token(账号凭据,隐私);stsSession.on(子路由恒 0,
语义未确认,做了必是错误状态);update.introduction(长文本)、progress/action
(升级操作不做——只读原则);其余空 sid 与 WRITE 类配置下发(只读原则)。

已知限制:
  1. 子路由自身数据为低频推送(state 存储里最近一次 reported 距今数天),
     实体多为静态配置回显,更新滞后属正常。
  2. update.version 实测为 "NoVersion"(云端不给子路由单独版本号),实体可能
     长期显示该值。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_STS_SESSION_SID = "stsSession"
_UPDATE_SID = "update"
_ROUTER_CONFIG_SID = "routerConfig"


def _config(field: str):
    def reader(device: DeviceContext) -> dict[str, Any]:
        return {"native_value": device.value(_ROUTER_CONFIG_SID, field)}
    return reader


def _flag(field: str):
    def reader(device: DeviceContext) -> dict[str, Any]:
        value = device.value(_ROUTER_CONFIG_SID, field)
        is_on = None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            is_on = bool(value)
        elif isinstance(value, bool):
            is_on = value
        return {"is_on": is_on}
    return reader


class ProductK1G3Adapter:
    """华为凌霄子母路由 Q7 网线版 子路由(只读,自身视角)。"""

    prod_id = "K1G3"

    def speaker_capabilities(self, context: DeviceContext) -> frozenset[str]:
        return frozenset()

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        specs: list[EntitySpec] = []

        # ---- 1. 无线标识(stsSession)----
        specs.append(
            EntitySpec(
                platform="sensor",
                key="wifi_bssid",
                name="WiFi BSSID",
                state=lambda device: {
                    "native_value": device.value(_STS_SESSION_SID, "BSSID")
                },
                metadata={"entity_category": "diagnostic"},
            )
        )
        specs.append(
            EntitySpec(
                platform="sensor",
                key="wifi_ssid",
                name="WiFi SSID",
                state=lambda device: {
                    "native_value": device.value(_STS_SESSION_SID, "SSID")
                },
                metadata={"entity_category": "diagnostic"},
            )
        )

        # ---- 2. 固件(update)----
        specs.append(
            EntitySpec(
                platform="sensor",
                key="firmware_version",
                name="固件版本",
                state=lambda device: {
                    "native_value": device.value(_UPDATE_SID, "version")
                },
                metadata={"entity_category": "diagnostic"},
            )
        )

        # ---- 3. 工作配置回显(routerConfig)----
        for field, key, name in (
            ("workMode", "work_mode", "工作模式"),
            ("powerMode", "power_mode", "功率模式"),
            ("bandwidth2g", "bandwidth_2g", "2.4G 带宽"),
            ("bandwidth5g", "bandwidth_5g", "5G 带宽"),
            ("networkChannelMode", "channel_plan_mode", "信道计划模式"),
        ):
            specs.append(
                EntitySpec(
                    platform="sensor",
                    key=key,
                    name=name,
                    state=_config(field),
                    metadata={"entity_category": "diagnostic"},
                )
            )
        for field, key, name in (
            ("ipv6Switch", "ipv6_enabled", "IPv6 开关"),
            ("dualbandSwitch", "dualband_enabled", "双频合一"),
        ):
            specs.append(
                EntitySpec(
                    platform="binary_sensor",
                    key=key,
                    name=name,
                    state=_flag(field),
                    metadata={"entity_category": "diagnostic"},
                )
            )

        return tuple(specs)


ADAPTER = ProductK1G3Adapter()
