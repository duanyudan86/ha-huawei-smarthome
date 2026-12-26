"""User-contributed protocol for Huawei product 256V (荣耀智慧屏 X1 4G内存版).

deviceModel ``LOK``, manufacturer 荣耀 (HONOR), WiFi, deviceTypeId ``0A8``.
Profile: https://smarthome-drcn.dbankcdn.com/device/guide/256V/256V.json

真机验证（2026-10-13，X1 4G内存版）：

- 状态读取**正常**：``devicestate.screenState`` 与 ``remotecontrol.version``
  均能回读。
- 真机上报的服务集很薄：``screen`` / ``switch`` / ``speaker`` 等同代华为智慧屏
  （V0B3/V0A2）实测存在的正规云控服务，本机均未上报。
- 电源写入**无效**：``devicestate.screenState`` 写入后设备无反应，与 V0B3 同字段
  实测被拒（``errcode=-1``）的家族记录一致。
- 智慧生活 App 的遥控器功能**必须与设备同局域网**（远程不可用），说明该机型的
  控制面走本地通道，云端下行控制不可用。

因此控制走**局域网 WebSocket 遥控**（协议逆向自旧版智慧生活插件
``com.huawei.hdpartner`` 2.0.10.350，实现内联在本文件中）：云端
``remotecontrol`` 服务数据下发 ``ip_addr`` 与 ``access_token``，适配器据此连接
``ws://<ip>:8887`` 完成 X25519/Ed25519/AES-GCM 握手后发送按键指令。

实体：

- ``sensor`` 屏幕状态 <- ``devicestate.screenState`` (熄屏/在线/离线)
- ``sensor`` 固件版本 <- ``remotecontrol.version`` (diagnostic)
- ``button`` 遥控按键（电源/主页/返回/菜单/方向/确定/音量加减）：按下时读取
  ``remotecontrol.ip_addr`` 与 ``remotecontrol.access_token`` 后经局域网发送。
- ``camera`` 屏幕快照（``screen_snapshot``）：复用局域网基础模式 WebSocket 发送
  ``screencap:{"version":2}``，在内存中重组电视回传的图片分片并返回，不落盘；
  结果短时缓存以合并前端连续请求。能力取决于电视是否回 ``transferscreencap:``。

刻意不暴露：

- 透传通道 ``putCommand``/``reportCommand``*：payload 语法未公开，App 遥控不走云端。
- 控制中心等其它 tvcontrollerclient 能力：未实现。
- ``remotecontrol`` 其余字段：``mask``/``gateway_mac`` 等属网络隐私且未使用。
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import itertools
import json
import logging
import secrets
import time
import weakref
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import aiohttp
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .api import EntitySpec
from .context import DeviceContext

_LOGGER = logging.getLogger(__name__)

DEFAULT_PORT = 8887
_REQUEST_TIMEOUT = 10.0
_HEARTBEAT_SECONDS = 30.0
_EXCHANGE_PREFIX = "exchange:"
_EXCHANGE2_PREFIX = "exchange2:"
_EXCHANGE_SUCCESS_PREFIX = "exchangesuccess:"
_AES_GCM_NONCE_SIZE = 12
_AES_GCM_TAG_SIZE = 16
_MAX_SESSION_KEY_SIZE = 64
_PROTOCOL_VERSION = 1
_CLIENT_INDEX = itertools.count(1)
_SCREENSHOT_COMMAND = 'screencap:{"version":2}'
_TRANSFER_SCREENSHOT_PREFIX = "transferscreencap:"
_SCREENSHOT_NOT_SUPPORTED_PREFIX = "screencapnotsupport:"
_SCREENSHOT_TIMEOUT = 20.0
_MAX_SCREENSHOT_SIZE = 20 * 1024 * 1024
_MAX_WS_MESSAGE_SIZE = 32 * 1024 * 1024


class LanRemoteError(RuntimeError):
    pass


class LanScreenshotNotSupportedError(LanRemoteError):
    """The TV explicitly reported ``screencapnotsupport:``."""

    pass


@dataclass(frozen=True, slots=True)
class RemoteAccessToken:
    public_key: bytes
    access_code: bytes
    version: str = ""


def parse_remote_access_token(raw: Any) -> RemoteAccessToken:
    payload: Any = raw
    for _ in range(3):
        if isinstance(payload, Mapping):
            break
        if not isinstance(payload, str) or not payload.strip():
            raise LanRemoteError("设备未上报 remotecontrol.access_token")
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError) as err:
            raise LanRemoteError("remotecontrol.access_token 不是合法 JSON") from err
    if not isinstance(payload, Mapping):
        raise LanRemoteError("remotecontrol.access_token 格式错误")

    public_key = _b64_decode(_pick(payload, ("info",)))
    access_code = _b64_decode(_pick(payload, ("accesscode", "accessCode")))
    if len(public_key) != 32:
        raise LanRemoteError("access_token.info 不是有效的 Ed25519 公钥")
    if not access_code or len(access_code) > 64:
        raise LanRemoteError("access_token.accesscode 长度异常")
    version = _pick(payload, ("version",))
    return RemoteAccessToken(
        public_key=public_key,
        access_code=access_code,
        version=str(version) if version is not None else "",
    )


def _pick(payload: Mapping[str, Any], names: tuple[str, ...]) -> Any:
    for name in names:
        value = payload.get(name)
        if value is not None and value != "":
            return value
    wanted = {name.casefold() for name in names}
    for key, value in payload.items():
        if (
            isinstance(key, str)
            and key.strip().casefold() in wanted
            and value is not None
            and value != ""
        ):
            return value
    return None


def _android_b64(data: bytes) -> str:
    """模拟 Android ``Base64.encodeToString(data, Base64.DEFAULT)``。

    ``DEFAULT`` 每 76 个字符换行并以 ``\\n`` 结尾；对短数据等价于末尾补一个换行。
    """

    encoded = base64.b64encode(data).decode("ascii")
    lines = [encoded[index : index + 76] for index in range(0, len(encoded), 76)]
    return "\n".join(lines) + "\n"


def _b64_decode(value: Any) -> bytes:
    if not isinstance(value, str):
        raise LanRemoteError("Base64 字段缺失")
    compact = "".join(value.split())
    if not compact:
        raise LanRemoteError("Base64 字段为空")
    try:
        return base64.b64decode(compact, validate=True)
    except ValueError as err:
        raise LanRemoteError("Base64 解码失败") from err


def _aes_gcm_encrypt(plain: bytes, key: bytes, *, prefixed: bool = True) -> bytes:
    """``0x00 || nonce(12) || ciphertext+tag``，与 App 的 AesGcmUtil 一致。"""

    nonce = secrets.token_bytes(_AES_GCM_NONCE_SIZE)
    ciphertext = AESGCM(key).encrypt(nonce, plain, None)
    body = nonce + ciphertext
    return b"\x00" + body if prefixed else body


def _aes_gcm_decrypt(payload: bytes, key: bytes, label: str) -> tuple[bytes, bool]:
    """依次尝试 ``版本字节 || nonce(12) || ct+tag`` 与 ``nonce(12) || ct+tag`` 布局。

    返回 ``(明文, 是否带版本字节前缀)``，调用方按同一布局加密后续报文。
    """

    if not payload:
        raise LanRemoteError(f"{label} 密文为空")
    candidates: list[tuple[bool, bytes, bytes]] = []
    if len(payload) > _AES_GCM_NONCE_SIZE + _AES_GCM_TAG_SIZE:
        candidates.append(
            (
                True,
                payload[1 : 1 + _AES_GCM_NONCE_SIZE],
                payload[1 + _AES_GCM_NONCE_SIZE :],
            )
        )
        candidates.append(
            (
                False,
                payload[:_AES_GCM_NONCE_SIZE],
                payload[_AES_GCM_NONCE_SIZE:],
            )
        )
    aes_gcm = AESGCM(key)
    for prefixed, nonce, ciphertext in candidates:
        try:
            return aes_gcm.decrypt(nonce, ciphertext, None), prefixed
        except (InvalidTag, ValueError):
            continue
    raise LanRemoteError(
        f"{label} 解密失败（长度 {len(payload)}，前 4 字节 {payload[:4].hex()}）"
    )


def _format_host(host: str) -> str:
    try:
        address = ipaddress.ip_address(host.strip())
    except ValueError as err:
        raise LanRemoteError(f"remotecontrol.ip_addr 不是合法 IP: {host!r}") from err
    if address.version == 6:
        return f"[{address.compressed}]"
    return address.compressed


class LanTvRemoteClient:
    def __init__(
        self,
        host: str,
        access_token: str,
        *,
        port: int = DEFAULT_PORT,
    ) -> None:
        self.host = host
        self.port = port
        self.access_token = access_token
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._session: aiohttp.ClientSession | None = None
        self._shared_key: bytes | None = None
        self._session_id: str | None = None
        self._prefixed_payload = True
        self._seq = 0
        self._lock = asyncio.Lock()
        self._reader_task: asyncio.Task[None] | None = None
        self._close_task: asyncio.Task[None] | None = None
        self._screenshot_future: asyncio.Future[bytes] | None = None
        self._screenshot_chunks: bytearray | None = None
        self._screenshot_name: str | None = None
        self._screenshot_size = 0
        self._screenshot_image: bytes | None = None
        self._screenshot_at: float | None = None

    def __repr__(self) -> str:
        return f"LanTvRemoteClient(host={self.host!r}, port={self.port})"

    def _is_connected(self) -> bool:
        return (
            self._ws is not None
            and not self._ws.closed
            and self._shared_key is not None
            and self._session_id is not None
        )

    async def async_send_key(self, keycode: int) -> None:
        await self._async_send_command(str(int(keycode)))

    async def async_send_key_event(self, keycode: int, event: int) -> None:
        if event not in (0, 1):
            raise ValueError("event 只能是 0（按下）或 1（抬起）")
        await self._async_send_command(f"event:{event};keycode:{int(keycode)}")

    async def async_capture_screen(
        self,
        *,
        timeout: float = _SCREENSHOT_TIMEOUT,
        max_age: float = 0.0,
    ) -> bytes:
        """Request one screenshot and return the reassembled bytes from memory.

        ``max_age`` reuses the most recent frame within that many seconds.
        Nothing is written to disk.
        """

        if timeout <= 0:
            raise ValueError("timeout 必须大于 0")
        if max_age < 0:
            raise ValueError("max_age 不能为负数")
        async with self._lock:
            if (
                max_age > 0
                and self._screenshot_image is not None
                and self._screenshot_at is not None
                and time.monotonic() - self._screenshot_at < max_age
            ):
                return self._screenshot_image
            if not self._is_connected():
                await self._async_connect_locked()

            future: asyncio.Future[bytes] = (
                asyncio.get_running_loop().create_future()
            )
            self._screenshot_future = future
            self._screenshot_chunks = bytearray()
            self._screenshot_name = None
            self._screenshot_size = 0
            try:
                try:
                    await self._async_write_command_locked(_SCREENSHOT_COMMAND)
                except (
                    aiohttp.ClientError,
                    OSError,
                    asyncio.TimeoutError,
                ) as err:
                    raise LanRemoteError(f"发送截屏指令失败: {err}") from err
                try:
                    image = await asyncio.wait_for(future, timeout)
                except asyncio.TimeoutError as err:
                    raise LanRemoteError(
                        f"电视截屏超时（{timeout:g} 秒）"
                    ) from err

                name = self._screenshot_name or ""
                if self._is_connected():
                    ack = _TRANSFER_SCREENSHOT_PREFIX + json.dumps(
                        {"action": 2, "name": name},
                        separators=(",", ":"),
                        ensure_ascii=False,
                    )
                    try:
                        await self._async_write_command_locked(ack)
                    except (
                        aiohttp.ClientError,
                        OSError,
                        asyncio.TimeoutError,
                    ) as err:
                        _LOGGER.debug("发送截屏 ACK 失败: %s", err)

                self._screenshot_image = image
                self._screenshot_at = time.monotonic()
                return image
            finally:
                if self._screenshot_future is future:
                    self._screenshot_future = None
                    self._screenshot_chunks = None
                    self._screenshot_name = None
                    self._screenshot_size = 0
                if future.done() and not future.cancelled():
                    future.exception()

    async def _async_send_command(self, cmd: str) -> None:
        async with self._lock:
            if not self._is_connected():
                await self._async_connect_locked()
            try:
                await self._async_write_command_locked(cmd)
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError) as err:
                _LOGGER.debug("局域网遥控发送失败，重连后重试一次: %s", err)
                await self._async_disconnect_locked()
                await self._async_connect_locked()
                await self._async_write_command_locked(cmd)

    async def _async_write_command_locked(self, cmd: str) -> None:
        ws = self._ws
        shared_key = self._shared_key
        session_id = self._session_id
        if ws is None or ws.closed or shared_key is None or session_id is None:
            raise LanRemoteError("局域网遥控连接已断开")
        seq = self._seq
        self._seq += 1
        payload = json.dumps(
            {
                "cmd": cmd,
                "seq": seq,
                "sessionid": session_id,
                "version": _PROTOCOL_VERSION,
            },
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        frame = _android_b64(
            _aes_gcm_encrypt(payload, shared_key, prefixed=self._prefixed_payload)
        )
        _LOGGER.debug("发送局域网遥控指令 %r (seq=%d)", cmd, seq)
        await ws.send_str(frame)

    async def _async_connect_locked(self) -> None:
        await self._async_disconnect_locked()
        access = parse_remote_access_token(self.access_token)
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        client_index = next(_CLIENT_INDEX)
        url = (
            f"ws://{_format_host(self.host)}:{self.port}"
            f"?clientIndex={client_index}&purpose=remoteControl"
        )
        _LOGGER.debug("连接局域网遥控 WebSocket: %s", url)
        try:
            ws = await self._session.ws_connect(
                url,
                heartbeat=_HEARTBEAT_SECONDS,
                autoping=True,
                max_msg_size=_MAX_WS_MESSAGE_SIZE,
            )
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError) as err:
            raise LanRemoteError(f"连接电视局域网遥控端口失败: {err}") from err

        try:
            shared_key, session_id, prefixed_payload = await asyncio.wait_for(
                self._async_handshake(ws, access),
                timeout=_REQUEST_TIMEOUT,
            )
        except asyncio.TimeoutError as err:
            await _close_quietly(ws)
            raise LanRemoteError("电视局域网遥控握手超时") from err
        except (aiohttp.ClientError, OSError) as err:
            await _close_quietly(ws)
            raise LanRemoteError(f"电视局域网遥控握手失败: {err}") from err
        except BaseException:
            await _close_quietly(ws)
            raise

        self._ws = ws
        self._shared_key = shared_key
        self._session_id = session_id
        self._prefixed_payload = prefixed_payload
        self._seq = 0
        self._reader_task = asyncio.get_running_loop().create_task(
            self._async_read_loop(ws)
        )
        _LOGGER.debug("局域网遥控握手完成: %s", self)

    async def _async_read_loop(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        try:
            async for message in ws:
                if message.type is aiohttp.WSMsgType.TEXT:
                    self._handle_server_text(str(message.data))
                elif message.type is aiohttp.WSMsgType.ERROR:
                    _LOGGER.debug("局域网遥控 WebSocket 出错: %s", ws.exception())
                    break
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
            _LOGGER.debug("局域网遥控 WebSocket 读循环异常退出", exc_info=True)
        finally:
            self._fail_pending_screenshot(
                LanRemoteError("局域网遥控连接已断开")
            )

    def _handle_server_text(self, raw: str) -> None:
        shared_key = self._shared_key
        if shared_key is None or not raw.strip():
            return
        try:
            plain, _ = _aes_gcm_decrypt(
                _b64_decode(raw), shared_key, "电视局域网消息"
            )
            payload = json.loads(plain.decode("utf-8"))
        except (LanRemoteError, UnicodeDecodeError, ValueError) as err:
            _LOGGER.debug("忽略无法解析的局域网通道消息: %s", err)
            return
        if not isinstance(payload, Mapping):
            _LOGGER.debug("忽略非对象局域网消息: %r", payload)
            return
        cmd = _pick(payload, ("cmd", "mCmd"))
        if not isinstance(cmd, str) or not cmd:
            _LOGGER.debug("忽略缺少 cmd 的局域网消息: %r", payload)
            return
        if cmd.startswith(_TRANSFER_SCREENSHOT_PREFIX):
            self._handle_screenshot_chunk(
                cmd[len(_TRANSFER_SCREENSHOT_PREFIX) :]
            )
        elif cmd.startswith(_SCREENSHOT_NOT_SUPPORTED_PREFIX):
            self._fail_pending_screenshot(
                LanScreenshotNotSupportedError("电视不支持局域网截屏")
            )
        else:
            _LOGGER.debug("收到局域网通道消息 cmd=%r", cmd[:120])

    def _handle_screenshot_chunk(self, body: str) -> None:
        future = self._screenshot_future
        if future is None or future.done():
            _LOGGER.debug("忽略无等待请求的截屏分片")
            return
        try:
            payload = json.loads(body)
        except ValueError:
            self._fail_pending_screenshot(
                LanRemoteError("电视截屏分片不是合法 JSON")
            )
            return
        if not isinstance(payload, Mapping):
            self._fail_pending_screenshot(
                LanRemoteError("电视截屏分片格式错误")
            )
            return
        try:
            action = int(payload.get("action"))
        except (TypeError, ValueError):
            self._fail_pending_screenshot(
                LanRemoteError("电视截屏响应缺少合法 action")
            )
            return
        if action != 1:
            _LOGGER.debug("忽略截屏非数据动作: action=%r", action)
            return
        try:
            chunk = _b64_decode(payload.get("data"))
        except LanRemoteError as err:
            self._fail_pending_screenshot(
                LanRemoteError(f"电视截屏数据解码失败: {err}")
            )
            return
        if not chunk:
            return
        name = payload.get("name")
        if isinstance(name, str) and name:
            if self._screenshot_name is None:
                self._screenshot_name = name
            elif self._screenshot_name != name:
                _LOGGER.debug(
                    "截屏文件名变化，继续当前请求: %r -> %r",
                    self._screenshot_name,
                    name,
                )
        elif self._screenshot_name is None:
            self._screenshot_name = "screenshot"
        try:
            size = int(payload.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        if size > 0:
            self._screenshot_size = size
        chunks = self._screenshot_chunks
        if chunks is None:
            self._fail_pending_screenshot(
                LanRemoteError("截屏重组缓冲不可用")
            )
            return
        if len(chunks) + len(chunk) > _MAX_SCREENSHOT_SIZE:
            self._fail_pending_screenshot(
                LanRemoteError(
                    f"电视截屏超过上限（{_MAX_SCREENSHOT_SIZE} 字节）"
                )
            )
            return
        chunks.extend(chunk)
        if self._screenshot_size and len(chunks) < self._screenshot_size:
            _LOGGER.debug(
                "收到截屏分片: %d / %d 字节",
                len(chunks),
                self._screenshot_size,
            )
            return
        if not chunks:
            return
        future.set_result(bytes(chunks))
        _LOGGER.debug(
            "截屏重组完成: name=%r size=%d",
            self._screenshot_name,
            len(chunks),
        )

    def _fail_pending_screenshot(self, error: LanRemoteError) -> None:
        future = self._screenshot_future
        if future is not None and not future.done():
            future.set_exception(error)

    async def _async_handshake(
        self,
        ws: aiohttp.ClientWebSocketResponse,
        access: RemoteAccessToken,
    ) -> tuple[bytes, str, bool]:
        client_private = X25519PrivateKey.generate()
        client_public = client_private.public_key().public_bytes(
            serialization.Encoding.Raw,
            serialization.PublicFormat.Raw,
        )
        await ws.send_str(_EXCHANGE_PREFIX + _android_b64(client_public))

        reply = await _receive_text(ws, _EXCHANGE_PREFIX, "等待电视 exchange 响应")
        try:
            server_key_payload = json.loads(
                _b64_decode(reply[len(_EXCHANGE_PREFIX) :]).decode("utf-8")
            )
        except ValueError as err:
            raise LanRemoteError("电视 exchange 响应不是合法 JSON") from err
        if not isinstance(server_key_payload, dict):
            raise LanRemoteError("电视 exchange 响应格式错误")
        server_public = _b64_decode(server_key_payload.get("publickey"))
        encrypted_signature = _b64_decode(server_key_payload.get("encryptdata"))
        if len(server_public) != 32:
            raise LanRemoteError("电视 X25519 公钥长度异常")

        try:
            shared_key = client_private.exchange(
                X25519PublicKey.from_public_bytes(server_public)
            )
        except ValueError as err:
            raise LanRemoteError("计算 X25519 共享密钥失败") from err

        signature, prefixed_payload = _aes_gcm_decrypt(
            encrypted_signature, shared_key, "电视 exchange 签名"
        )
        try:
            Ed25519PublicKey.from_public_bytes(access.public_key).verify(
                signature,
                server_public + client_public,
            )
        except InvalidSignature as err:
            raise LanRemoteError("电视身份签名校验失败（access_token 可能已过期）") from err

        await ws.send_str(
            _EXCHANGE2_PREFIX
            + _android_b64(
                _aes_gcm_encrypt(
                    access.access_code,
                    shared_key,
                    prefixed=prefixed_payload,
                )
            )
        )
        _LOGGER.debug(
            "局域网遥控握手布局: %s",
            "前缀字节" if prefixed_payload else "裸 nonce",
        )

        success = await _receive_text(
            ws, _EXCHANGE_SUCCESS_PREFIX, "等待电视 exchangesuccess 响应"
        )
        session_key, _ = _aes_gcm_decrypt(
            _b64_decode(success[len(_EXCHANGE_SUCCESS_PREFIX) :]),
            shared_key,
            "电视 exchangesuccess 会话密钥",
        )
        if not session_key or len(session_key) > _MAX_SESSION_KEY_SIZE:
            raise LanRemoteError(
                f"电视下发的会话密钥长度异常（{len(session_key)} 字节）"
            )
        return shared_key, _android_b64(session_key), prefixed_payload

    async def _async_disconnect_locked(self) -> None:
        ws, self._ws = self._ws, None
        reader, self._reader_task = self._reader_task, None
        self._fail_pending_screenshot(
            LanRemoteError("局域网遥控连接已断开")
        )
        self._shared_key = None
        self._session_id = None
        self._screenshot_image = None
        self._screenshot_at = None
        if reader is not None:
            reader.cancel()
            try:
                await reader
            except asyncio.CancelledError:
                pass
            except Exception:
                _LOGGER.debug("局域网遥控读循环退出异常", exc_info=True)
        if ws is not None:
            await _close_quietly(ws)

    async def async_close(self) -> None:
        self._fail_pending_screenshot(LanRemoteError("局域网遥控连接已关闭"))
        async with self._lock:
            await self._async_disconnect_locked()
            session, self._session = self._session, None
        if session is not None and not session.closed:
            await session.close()

    def close(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            _LOGGER.debug("无运行中的事件循环，跳过局域网遥控连接关闭: %s", self)
            return
        if loop.is_closed() or (
            self._close_task is not None and not self._close_task.done()
        ):
            return
        self._close_task = loop.create_task(self.async_close())


async def _receive_text(
    ws: aiohttp.ClientWebSocketResponse,
    expected_prefix: str,
    stage: str,
) -> str:
    while True:
        message = await ws.receive()
        if message.type is aiohttp.WSMsgType.TEXT:
            text = str(message.data)
            if text.startswith(expected_prefix):
                return text
            _LOGGER.debug("忽略握手阶段的无关文本消息: %r", text[:64])
            continue
        if message.type is aiohttp.WSMsgType.BINARY:
            continue
        if message.type in (
            aiohttp.WSMsgType.CLOSE,
            aiohttp.WSMsgType.CLOSING,
            aiohttp.WSMsgType.CLOSED,
            aiohttp.WSMsgType.ERROR,
        ):
            reason = message.extra if isinstance(message.extra, str) else ""
            raise LanRemoteError(
                f"{stage}：电视关闭了连接（{message.type.name} "
                f"code={message.data!r} reason={reason!r}）"
            )
        continue


async def _close_quietly(ws: aiohttp.ClientWebSocketResponse) -> None:
    if ws.closed:
        return
    try:
        await ws.close()
    except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
        _LOGGER.debug("关闭局域网遥控 WebSocket 时出错", exc_info=True)


_clients: "weakref.WeakKeyDictionary[DeviceContext, LanTvRemoteClient]" = (
    weakref.WeakKeyDictionary()
)


def get_lan_remote_client(
    context: DeviceContext,
    host: str,
    access_token: str,
    *,
    port: int = DEFAULT_PORT,
) -> LanTvRemoteClient:
    client = _clients.get(context)
    if (
        client is not None
        and client.host == host
        and client.port == port
        and client.access_token == access_token
    ):
        return client

    if client is not None:
        client.close()
    new_client = LanTvRemoteClient(host, access_token, port=port)
    _clients[context] = new_client
    context.add_close_callback(new_client.close)
    return new_client


_DEVICE_STATE_SID = "devicestate"
_SCREEN_STATE_FIELD = "screenState"
_SCREEN_STATE_FALLBACK_LABELS = {0: "熄屏", 1: "在线", 2: "离线"}

_REMOTE_CONTROL_SID = "remotecontrol"
_FIRMWARE_FIELD = "version"
_REMOTE_HOST_FIELDS = ("ip_addr", "ipAddr")
_REMOTE_ACCESS_TOKEN_FIELDS = ("access_token", "accessToken")
_SNAPSHOT_CACHE_SECONDS = 2.0

_REMOTE_BUTTONS: tuple[tuple[str, str, int], ...] = (
    ("remote_power", "电源", 26),
    ("remote_home", "主页", 3),
    ("remote_back", "返回", 4),
    ("remote_menu", "菜单", 82),
    ("remote_up", "方向上", 19),
    ("remote_down", "方向下", 20),
    ("remote_left", "方向左", 21),
    ("remote_right", "方向右", 22),
    ("remote_ok", "确定", 23),
    ("remote_volume_up", "音量加", 24),
    ("remote_volume_down", "音量减", 25),
)


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else number


def _field(
    profile: Mapping[str, Any],
    sid: str,
    name: str,
) -> Mapping[str, Any] | None:
    for service in profile.get("services", ()):
        if not isinstance(service, Mapping) or service.get("serviceId") != sid:
            continue
        for characteristic in service.get("characteristics", ()):
            if (
                isinstance(characteristic, Mapping)
                and characteristic.get("characteristicName") == name
            ):
                return characteristic
    return None


def _enum_labels(field: Mapping[str, Any] | None) -> dict[int, str]:
    labels: dict[int, str] = {}
    if not field:
        return labels
    for option in field.get("enumList", ()):
        if not isinstance(option, Mapping):
            continue
        value = _number(option.get("enumVal"))
        if not isinstance(value, int):
            continue
        label = option.get("descCh") or option.get("descEn")
        if isinstance(label, str) and label.strip():
            labels[value] = label.strip()
    return labels


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _key_kind(key: Any) -> str:
    return str(key).strip().replace("_", "").replace("-", "").casefold()


def _service_value(device: DeviceContext, sid: str, names: tuple[str, ...]) -> Any:
    for name in names:
        value = device.value(sid, name)
        if value is not None and value != "":
            return value
    service_state = getattr(device, "service_state", None)
    if callable(service_state):
        wanted = {_key_kind(name) for name in names}
        for key, value in service_state(sid).items():
            if _key_kind(key) in wanted and value is not None and value != "":
                return value
    return None


def _missing_credentials_message(context: DeviceContext) -> str:
    missing: list[str] = []
    if _text(_service_value(context, _REMOTE_CONTROL_SID, _REMOTE_HOST_FIELDS)) is None:
        missing.append(_REMOTE_HOST_FIELDS[0])
    if (
        _normalize_access_token(
            _service_value(context, _REMOTE_CONTROL_SID, _REMOTE_ACCESS_TOKEN_FIELDS)
        )
        is None
    ):
        missing.append(_REMOTE_ACCESS_TOKEN_FIELDS[0])
    service_state = getattr(context, "service_state", None)
    fields: list[str] = []
    if callable(service_state):
        fields = sorted(str(key) for key in service_state(_REMOTE_CONTROL_SID))
    existing = "、".join(fields) if fields else "无"
    return (
        f"设备未上报局域网遥控凭据（缺少 {' / '.join(missing)}；"
        f"remotecontrol 现有字段: {existing}）"
    )


def _normalize_access_token(raw: Any) -> str | None:
    text = _text(raw)
    if text is not None:
        return text
    if isinstance(raw, Mapping):
        return json.dumps(raw, ensure_ascii=False, separators=(",", ":"))
    return None


def _remote_button_spec(key: str, name: str, keycode: int) -> EntitySpec:
    async def press(context: DeviceContext, _data: Mapping[str, Any]) -> None:
        host = _text(
            _service_value(context, _REMOTE_CONTROL_SID, _REMOTE_HOST_FIELDS)
        )
        access_token = _normalize_access_token(
            _service_value(context, _REMOTE_CONTROL_SID, _REMOTE_ACCESS_TOKEN_FIELDS)
        )
        if host is None or access_token is None:
            raise LanRemoteError(_missing_credentials_message(context))
        client = get_lan_remote_client(context, host, access_token)
        await client.async_send_key(keycode)

    return EntitySpec(
        platform="button",
        key=key,
        name=name,
        state=lambda _context: {},
        actions={"press": press},
    )


def _snapshot_spec() -> EntitySpec:
    async def snapshot(context: DeviceContext, _data: Mapping[str, Any]) -> bytes:
        host = _text(
            _service_value(context, _REMOTE_CONTROL_SID, _REMOTE_HOST_FIELDS)
        )
        access_token = _normalize_access_token(
            _service_value(context, _REMOTE_CONTROL_SID, _REMOTE_ACCESS_TOKEN_FIELDS)
        )
        if host is None or access_token is None:
            raise LanRemoteError(_missing_credentials_message(context))
        client = get_lan_remote_client(context, host, access_token)
        return await client.async_capture_screen(
            max_age=_SNAPSHOT_CACHE_SECONDS,
        )

    return EntitySpec(
        platform="camera",
        key="screen_snapshot",
        name="屏幕快照",
        state=lambda _context: {},
        actions={"snapshot": snapshot},
    )


def _sensor_spec(
    key: str,
    name: str,
    read: Any,
    metadata: Mapping[str, Any] | None = None,
) -> EntitySpec:
    def state(device: DeviceContext) -> Mapping[str, Any]:
        return {"native_value": read(device)}

    return EntitySpec(
        platform="sensor",
        key=key,
        name=name,
        state=state,
        metadata=dict(metadata or {}),
    )


class Product256VAdapter:
    """荣耀智慧屏 X1 4G内存版 (LOK) 适配器。"""

    prod_id = "256V"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        profile = context.profile
        if profile is None:
            return ()

        entities: list[EntitySpec] = []

        if context.has_service(_DEVICE_STATE_SID):
            field = _field(profile, _DEVICE_STATE_SID, _SCREEN_STATE_FIELD)
            labels = _enum_labels(field) or _SCREEN_STATE_FALLBACK_LABELS

            def read_screen_state(device: DeviceContext) -> str | None:
                state = _number(device.value(_DEVICE_STATE_SID, _SCREEN_STATE_FIELD))
                if state is None:
                    return None
                return labels.get(state) or str(state)

            entities.append(
                _sensor_spec("screen_state", "屏幕状态", read_screen_state)
            )

        if context.has_service(_REMOTE_CONTROL_SID):
            firmware_field = _field(profile, _REMOTE_CONTROL_SID, _FIRMWARE_FIELD)
            if firmware_field is not None:
                entities.append(
                    _sensor_spec(
                        "firmware_version",
                        "固件版本",
                        lambda device: device.value(
                            _REMOTE_CONTROL_SID, _FIRMWARE_FIELD
                        ),
                        {"entity_category": "diagnostic"},
                    )
                )
            entities.extend(
                _remote_button_spec(key, name, keycode)
                for key, name, keycode in _REMOTE_BUTTONS
            )
            entities.append(_snapshot_spec())

        return tuple(entities)


ADAPTER = Product256VAdapter()
