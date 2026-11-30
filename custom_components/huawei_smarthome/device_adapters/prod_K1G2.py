"""Read-only state adapter for the HUAWEI WiFi Q7 router (华为凌霄子母路由 Q7 网线版, K1G2).

Profile: https://smarthome-drcn.dbankcdn.com/device/guide/K1G2/K1G2.json
**该 Profile 无 services 定义**(路由器类产品的华为云通病),因此没有可映射的
标准特征;本适配器不基于 Profile,而是映射华为云 MQTT 实际推送的
service_states 数据(44 个 sid,经真机 state 存储核实)。

设计原则:**只读状态面板**——路由器的重要操作(访客网络/重启/上网权限/固件
升级等)建议在智慧生活 App 完成,HA 侧不提供任何控制实体。全部实体无 actions,
纯状态回显。

实体划分(挂在主路由设备下):
  * sensor      周连接设备数      -> weekly.deviceNum
  * sensor      周峰值速率        -> weekly.maxSpeed      (单位未实测,可能 Mbps)
  * sensor      周流量            -> weekly.flow          (单位未实测)
  * sensor      最新接入设备      -> deviceAccess.name    (最近一次新设备接入)
  * sensor 诊断 WiFi SSID         -> stsSession.SSID
  * sensor 诊断 故障码            -> commonFaultDetection.code
  每台子路由(gwList,按 MAC 稳定建实体):
  * binary_sensor 子路由在线      -> gwList[].onlineStatus (connectivity)
  * sensor        子路由 IP      -> gwList[].ip
  * sensor        2.4G/5G 信道利用率 -> gwList[].apList[band].airUgage (%)
  * sensor        子路由挂载设备数 -> len(gwList[].devList) 在线项

未做实体(有意):bleSwitch/sleSwitch/ipv6Switch/handoverSwitch 等虽带 WRITE 权,
但 Profile 无特征定义、下发格式未验证、路由器配置影响全家网络——不做;
weekly.time/update/voiceXxx/homeCenter/batchCmd/router(Tokens) 等无面板价值或
涉隐私。子路由设备自身的配置/固件回显由 prod_K1G3.py 负责,本适配器的 gwList
面板覆盖全部子路由的运行数据(IP/信道利用率/挂载设备数)。

已知限制:
  1. 子路由实体按 setup 时 gwList 快照建实体(MAC 作稳定键,名称取当快);
     state 存储持久化使重启后数据通常已就绪。若云端换过 MAC 顺序,实体名不变、
     数据按 MAC 正确对位。
  2. apList band 0=2.4G / 1=5G(按信道利用率量级推断:2.4G 30-40%,5G 4-6%)。
  3. 周峰值速率/流量的单位 Profile 与推送均未标注,先不出单位,待实测补。
  4. 数据更新依赖云端 deviceDataChanged 推送(weekly 疑似天级,gwList 变更时推)。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_WEEKLY_SID = "weekly"
_DEVICE_ACCESS_SID = "deviceAccess"
_STS_SESSION_SID = "stsSession"
_FAULT_SID = "commonFaultDetection"
_GW_LIST_SID = "gwList"
_GW_LIST_FIELD = "gwList"


def _gw_entries(device: DeviceContext) -> list[Mapping[str, Any]]:
    raw = device.value(_GW_LIST_SID, _GW_LIST_FIELD)
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, Mapping) and item.get("mac")]
    return []


class ProductK1G2Adapter:
    """华为凌霄子母路由 Q7 网线版(主路由,只读面板)。"""

    prod_id = "K1G2"

    def speaker_capabilities(self, context: DeviceContext) -> frozenset[str]:
        return frozenset()

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        specs: list[EntitySpec] = []

        # ---- 1. 主路由周统计(weekly)----
        for field, key, name in (
            ("deviceNum", "weekly_device_count", "周连接设备数"),
            ("maxSpeed", "weekly_max_speed", "周峰值速率"),
            ("flow", "weekly_flow", "周流量"),
        ):
            specs.append(
                EntitySpec(
                    platform="sensor",
                    key=key,
                    name=name,
                    state=lambda device, f=field: {
                        "native_value": device.value(_WEEKLY_SID, f)
                    },
                    metadata={},
                )
            )

        # ---- 2. 最新接入设备(deviceAccess 事件态)----
        specs.append(
            EntitySpec(
                platform="sensor",
                key="latest_connected_device",
                name="最新接入设备",
                state=lambda device: {
                    "native_value": device.value(_DEVICE_ACCESS_SID, "name")
                },
                metadata={},
            )
        )

        # ---- 3. 诊断:SSID / 故障码 ----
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
        specs.append(
            EntitySpec(
                platform="sensor",
                key="fault_code",
                name="故障码",
                state=lambda device: {
                    "native_value": device.value(_FAULT_SID, "code")
                },
                metadata={"entity_category": "diagnostic"},
            )
        )

        # ---- 4. 子路由面板(gwList,MAC 作稳定键,只读)----
        for gw in _gw_entries(context):
            mac = str(gw.get("mac", ""))
            tag = mac.replace(":", "")[-6:].lower()
            gw_name = str(gw.get("name") or f"子路由 {tag}")
            specs.extend(_satellite_specs(mac, tag, gw_name))

        return tuple(specs)


def _satellite_specs(mac: str, tag: str, gw_name: str) -> tuple[EntitySpec, ...]:
    """一台子路由的只读实体(在线/IP/信道利用率×2/挂载设备数)。"""

    def _online(device: DeviceContext) -> dict[str, Any]:
        for gw in _gw_entries(device):
            if str(gw.get("mac")) == mac:
                return {"is_on": gw.get("onlineStatus") == 1}
        return {"is_on": None}

    def _field_value(field: str):
        def reader(device: DeviceContext) -> dict[str, Any]:
            for gw in _gw_entries(device):
                if str(gw.get("mac")) == mac:
                    return {"native_value": gw.get(field)}
            return {"native_value": None}
        return reader

    def _air_usage(band: int):
        def reader(device: DeviceContext) -> dict[str, Any]:
            for gw in _gw_entries(device):
                if str(gw.get("mac")) == mac:
                    for ap in gw.get("apList", ()) or ():
                        if isinstance(ap, Mapping) and ap.get("band") == band:
                            return {"native_value": ap.get("airUgage")}
            return {"native_value": None}
        return reader

    def _client_count(device: DeviceContext) -> dict[str, Any]:
        for gw in _gw_entries(device):
            if str(gw.get("mac")) == mac:
                dev_list = gw.get("devList", ()) or ()
                online = [
                    d for d in dev_list
                    if isinstance(d, Mapping) and d.get("onlineStatus") == 1
                ]
                return {"native_value": len(online)}
        return {"native_value": None}

    return (
        EntitySpec(
            platform="binary_sensor",
            key=f"sat_{tag}_online",
            name=f"{gw_name} 在线",
            state=_online,
            metadata={"device_class": "connectivity"},
        ),
        EntitySpec(
            platform="sensor",
            key=f"sat_{tag}_ip",
            name=f"{gw_name} IP",
            state=_field_value("ip"),
            metadata={"entity_category": "diagnostic"},
        ),
        EntitySpec(
            platform="sensor",
            key=f"sat_{tag}_air_2g",
            name=f"{gw_name} 2.4G 信道利用率",
            state=_air_usage(0),
            metadata={"unit": "%"},
        ),
        EntitySpec(
            platform="sensor",
            key=f"sat_{tag}_air_5g",
            name=f"{gw_name} 5G 信道利用率",
            state=_air_usage(1),
            metadata={"unit": "%"},
        ),
        EntitySpec(
            platform="sensor",
            key=f"sat_{tag}_clients",
            name=f"{gw_name} 挂载设备数",
            state=_client_count,
            metadata={},
        ),
    )


ADAPTER = ProductK1G2Adapter()
