import base64
import asyncio
import binascii
from uuid import uuid4
from typing import Literal, Callable, Awaitable
from weakref import WeakValueDictionary
from urllib.parse import urlsplit
from collections.abc import Mapping

from msgspec import DecodeError, ValidationError, json as msgjson
from starlette.types import Scope, Message as AsgiMessage
from starlette.websockets import WebSocket
from websockets.exceptions import ConnectionClosed

from gsuid_core.bot import _Bot
from gsuid_core.gss import gss
from gsuid_core.logger import logger
from gsuid_core.models import Message, MessageSend, MessageReceive
from gsuid_core.handler import _INBOUND_SLOTS, run_inbound_event
from gsuid_core.shutdown import shutdown_event
from gsuid_core.utils.upload import (
    SendPicMode,
    MediaHostError,
    upload_media,
    sanitize_host_error,
    get_media_host_manager,
)
from gsuid_core.utils.plugins_config.gs_config import send_pic_config, pic_upload_config

from ..config import PLATFORM_BOT_ID, ConfigStore, ServerConfig, AdapterConfig, config_store
from ..protocol.codec import (
    encode_send,
    decode_event,
    decode_frame,
    parse_event_meta,
    parse_mc_version,
    build_request_json,
    is_response_failed,
    extract_ping_version,
)
from ..protocol.models import McVersion, ServerStatus, QueqiaoResponse

UnderlyingSender = Callable[[str], Awaitable[None]]
UnderlyingCloser = Callable[[], Awaitable[None]]

_CONTROL_PACKET_TYPES = frozenset({"excute_delete_message", "excute_ban_user"})


def _get_platform_send_pic_mode() -> SendPicMode:
    raw = str(send_pic_config.get_config(PLATFORM_BOT_ID, "base64").data or "base64")
    if raw == "link":
        return "link"
    if raw == "link_local":
        return "link_local"
    if raw == "link_remote":
        return "link_remote"
    return "base64"


async def _resolve_outbound_image(seg: Message, mode: SendPicMode, bot_id: str) -> Message:
    if seg.type != "image" or not isinstance(seg.data, str):
        return seg
    raw = seg.data.strip()
    if not raw.startswith("base64://"):
        return seg

    try:
        image_bytes = base64.b64decode(raw[len("base64://") :])
    except (ValueError, binascii.Error) as exc:
        logger.warning(f"[MCAdapter] [{bot_id}] 图片 base64 解码失败({type(exc).__name__})，已降级为文本")
        return seg

    scope: Literal["all", "remote", "local"]
    instance_id: str | None = None
    if mode == "link_local":
        pic_srv = str(pic_upload_config.get_config("PicSrv").data or "").strip()
        parsed = urlsplit(pic_srv)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            logger.warning(f"[MCAdapter] [{bot_id}] 框架 PicSrv 未配置合法 HTTP(S) 地址，已降级为文本")
            return seg
        mgr = get_media_host_manager()
        has_enabled_local = any(
            item.policy.enabled and item.configured and item.entry.capabilities.kind == "local"
            for item in mgr.list_resolved_instances()
        )
        scope = "local"
        instance_id = None if has_enabled_local else "GsCore/local#default"
    else:
        if not bool(pic_upload_config.get_config("EnablePicSrv").data):
            logger.debug(f"[MCAdapter] [{bot_id}] 框架未开启图片转链接，已降级为文本")
            return seg
        scope = "remote" if mode == "link_remote" else "all"

    try:
        result = await upload_media(
            image_bytes,
            media_kind="image",
            scope=scope,
            instance_id=instance_id,
            auto_delete=True,
            purpose="chat_outbound",
            bot_id=bot_id,
            allow_fallback=True,
        )
    except MediaHostError as exc:
        detail = sanitize_host_error(str(exc))
        logger.warning(f"[MCAdapter] [{bot_id}] 图片转链失败({type(exc).__name__}: {detail})，已降级为文本")
        return seg

    url = result.url.strip()
    parsed_url = urlsplit(url)
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
        logger.warning(f"[MCAdapter] [{bot_id}] 图床返回非法 URL，已降级为文本")
        return seg
    return Message(type="image", data=f"link://{url}")


async def _resolve_outbound_images(send: MessageSend, bot_id: str) -> MessageSend:
    if not send.content:
        return send
    has_base64_image = any(
        seg.type == "image" and isinstance(seg.data, str) and seg.data.strip().startswith("base64://")
        for seg in send.content
    )
    if not has_base64_image:
        return send

    mode = _get_platform_send_pic_mode()
    if mode == "base64":
        return send

    resolved = [await _resolve_outbound_image(seg, mode, bot_id) for seg in send.content]
    return MessageSend(
        bot_id=send.bot_id,
        bot_self_id=send.bot_self_id,
        msg_id=send.msg_id,
        target_type=send.target_type,
        target_id=send.target_id,
        content=resolved,
        echo=send.echo,
    )


class QueqiaoApiError(RuntimeError):
    def __init__(
        self,
        bot_id: str,
        action: str,
        reason: str,
        *,
        code: int | None = None,
        response: QueqiaoResponse | None = None,
    ) -> None:
        self.bot_id = bot_id
        self.action = action
        self.reason = reason
        self.code = code
        self.response = response
        super().__init__(f"[{bot_id}] {action}: {reason}")


def _build_scope(bot_id: str) -> Scope:
    path = f"/ws/{bot_id}"
    return {
        "type": "websocket",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "scheme": "ws",
        "server": ("127.0.0.1", 0),
        "client": ("127.0.0.1", 0),
        "root_path": "",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": b"",
        "headers": [],
        "subprotocols": [],
        "state": {},
    }


class CoreSocket:
    def __init__(self, bot_id: str, on_send: Callable[[bytes], Awaitable[None]]) -> None:
        self._on_send = on_send
        self._closed = asyncio.Event()
        self._handshaked = False
        self.websocket = WebSocket(_build_scope(bot_id), self._receive, self._send)

    async def _receive(self) -> AsgiMessage:
        if not self._handshaked:
            self._handshaked = True
            return {"type": "websocket.connect"}
        await self._closed.wait()
        return {"type": "websocket.disconnect", "code": 1000}

    async def _send(self, message: AsgiMessage) -> None:
        if message["type"] != "websocket.send":
            return
        if "bytes" in message and isinstance(message["bytes"], (bytes, bytearray)):
            await self._on_send(bytes(message["bytes"]))
            return
        if "text" in message and isinstance(message["text"], str):
            await self._on_send(message["text"].encode("utf-8"))

    def shutdown(self) -> None:
        self._closed.set()


def _log_core_message(level_tag: str, text: str) -> None:
    level = level_tag.split("_")[-1].lower()
    if level == "warning":
        logger.warning(f"[MCAdapter] {text}")
    elif level == "error":
        logger.error(f"[MCAdapter] {text}")
    elif level == "success":
        logger.success(f"[MCAdapter] {text}")
    else:
        logger.info(f"[MCAdapter] {text}")


class ServerSession:
    def __init__(
        self,
        *,
        bot_id: str,
        server_name: str,
        mode: Literal["forward", "reverse"],
        sender: UnderlyingSender,
        closer: UnderlyingCloser,
        config_getter: Callable[[], AdapterConfig],
        auth_token_snapshot: str = "",
    ) -> None:
        self.bot_id = bot_id
        self.server_name = server_name
        self.mode = mode
        self.auth_token_snapshot = auth_token_snapshot

        self._sender = sender
        self._closer = closer
        self._config_getter = config_getter
        self._detected_mc_version: McVersion | None = None
        self._send_lock = asyncio.Lock()
        self._pending: dict[str, tuple[str, asyncio.Future[QueqiaoResponse]]] = {}
        self._slots = asyncio.Semaphore(_INBOUND_SLOTS)

        self._bot: _Bot | None = None
        self._core_socket: CoreSocket | None = None
        self._process_task: asyncio.Task[None] | None = None
        self._process_bot: _Bot | None = None
        self._probe_task: asyncio.Task[None] | None = None
        self._closed = False

    def cached_mc_version(self) -> McVersion | None:
        return self._detected_mc_version

    async def attach_core(self) -> None:
        socket = CoreSocket(self.bot_id, self.handle_core_outbound)
        bot = await gss.connect(socket.websocket, self.bot_id)
        self._core_socket = socket
        self._bot = bot
        self._ensure_process(bot)
        self._probe_task = asyncio.create_task(
            self._probe_status(),
            name=f"MCAdapter.probe.{self.bot_id}",
        )

    def _ensure_process(self, bot: _Bot) -> None:
        if self._process_task is not None and not self._process_task.done() and self._process_bot is bot:
            return
        if self._process_task is not None and not self._process_task.done():
            self._process_task.cancel()
        self._process_bot = bot
        self._process_task = asyncio.create_task(
            bot._process(shutdown_event),
            name=f"MCAdapter.process.{bot.bot_id}",
        )

    async def _cancel_background_tasks(self) -> None:
        probe = self._probe_task
        self._probe_task = None
        if probe is not None and not probe.done():
            probe.cancel()
            await asyncio.gather(probe, return_exceptions=True)

        process = self._process_task
        self._process_task = None
        self._process_bot = None
        if process is not None and not process.done():
            process.cancel()
            await asyncio.gather(process, return_exceptions=True)

    def _fail_pending(self, reason: str) -> None:
        pending = list(self._pending.items())
        self._pending.clear()
        for _echo, (action, fut) in pending:
            if not fut.done():
                fut.set_exception(QueqiaoApiError(self.bot_id, action, reason))

    async def close_for_replacement(self) -> None:
        # Close socket without gss.disconnect so the retained _Bot queue stays intact.
        self._closed = True
        self._fail_pending("连接被新会话替换")
        await self._cancel_background_tasks()
        socket = self._core_socket
        self._core_socket = None
        self._bot = None
        if socket is not None:
            socket.shutdown()
        await self._close_underlying_safe()

    async def detach_and_close(self) -> None:
        self._closed = True
        self._fail_pending("连接已断开")
        await self._cancel_background_tasks()
        socket = self._core_socket
        self._core_socket = None
        self._bot = None
        if socket is not None:
            socket.shutdown()
            await gss.disconnect(self.bot_id, socket.websocket)
        await self._close_underlying_safe()

    async def _close_underlying_safe(self) -> None:
        try:
            await self._closer()
        except (OSError, RuntimeError, ConnectionClosed):
            return

    async def send_text(self, payload: str) -> None:
        if self._closed:
            raise QueqiaoApiError(self.bot_id, "send", "连接已断开")
        async with self._send_lock:
            try:
                await self._sender(payload)
            except (OSError, RuntimeError, ConnectionClosed) as exc:
                raise QueqiaoApiError(self.bot_id, "send", f"发送失败: {exc}") from exc

    async def send_request(
        self,
        action: str,
        data: Mapping[str, object] | None,
        *,
        timeout: float,
    ) -> QueqiaoResponse:
        if self._closed:
            raise QueqiaoApiError(self.bot_id, action, "连接已断开")
        echo = uuid4().hex
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[QueqiaoResponse] = loop.create_future()
        self._pending[echo] = (action, fut)
        payload = build_request_json(action, data, echo)
        try:
            await self.send_text(payload)
            resp = await asyncio.wait_for(fut, timeout=timeout)
        except TimeoutError as exc:
            raise QueqiaoApiError(self.bot_id, action, f"请求超时（{timeout:.1f}s）") from exc
        except QueqiaoApiError:
            raise
        finally:
            self._pending.pop(echo, None)

        if is_response_failed(resp):
            reason = resp.message if resp.message else resp.status
            raise QueqiaoApiError(
                self.bot_id,
                action,
                reason,
                code=resp.code,
                response=resp,
            )
        return resp

    async def _probe_status(self) -> None:
        timeout = self._config_getter().default_timeout
        try:
            resp = await self.send_request("get_status", None, timeout=timeout)
        except asyncio.CancelledError:
            raise
        except QueqiaoApiError as exc:
            logger.debug(f"[MCAdapter] [{self.bot_id}] get_status 探测跳过: {exc.reason}")
            return

        ping_version = extract_ping_version(resp.data)
        server_type = ""
        server_version = ""
        if isinstance(resp.data, dict):
            raw_type = resp.data["server_type"] if "server_type" in resp.data else None
            raw_ver = resp.data["server_version"] if "server_version" in resp.data else None
            if isinstance(raw_type, str):
                server_type = raw_type
            if isinstance(raw_ver, str):
                server_version = raw_ver
        detected = parse_mc_version(server_type, server_version, ping_version)
        if detected is not None:
            self._detected_mc_version = detected
            logger.debug(f"[MCAdapter] [{self.bot_id}] 识别到 MC 版本: {detected}")

    async def handle_incoming_text(self, raw_text: str) -> None:
        decoded = decode_frame(raw_text)
        if decoded is None:
            return
        if isinstance(decoded, QueqiaoResponse):
            if decoded.echo is not None and decoded.echo in self._pending:
                _action, fut = self._pending.pop(decoded.echo)
                if not fut.done():
                    fut.set_result(decoded)
            return

        meta = parse_event_meta(decoded)
        if meta is not None:
            detected = parse_mc_version(meta.server_type, meta.server_version)
            if detected is not None and detected != self._detected_mc_version:
                self._detected_mc_version = detected

        msg = decode_event(
            decoded,
            bot_id=self.bot_id,
            bot_self_id=self._config_getter().bot_self_id,
        )
        if msg is None:
            return
        bot = self._bot
        if bot is None:
            return
        if bot.resolve_recall(msg):
            return
        bot._add_bg_task(asyncio.create_task(run_inbound_event(bot, msg, self._slots)))

    async def handle_core_outbound(self, raw_bytes: bytes) -> None:
        try:
            send = msgjson.decode(raw_bytes, type=MessageSend)
        except (DecodeError, ValidationError) as exc:
            logger.warning(f"[MCAdapter] [{self.bot_id}] 下发帧解码失败: {exc}")
            return

        content = send.content
        if content and content[0].type is not None and content[0].type.startswith("log_"):
            log_text = content[0].data if isinstance(content[0].data, str) else str(content[0].data)
            _log_core_message(content[0].type, log_text)
            return

        is_control = (
            content is not None
            and len(content) == 1
            and content[0].type is not None
            and content[0].type in _CONTROL_PACKET_TYPES
        )
        if is_control:
            ctrl_type = content[0].type if content is not None else "unknown"
            logger.warning(f"[MCAdapter] [{self.bot_id}] 暂不支持控制包 {ctrl_type}，已跳过")
            self._reply_empty_recall(send)
            return

        if send.echo:
            self._reply_empty_recall(send)

        if send.target_type is None:
            logger.debug(f"[MCAdapter] [{self.bot_id}] 忽略 target_type 为空的下发包")
            return

        cfg = self._config_getter()
        server_cfg = next((srv for srv in cfg.servers if srv.bot_id == self.bot_id), None)
        chat_image_cicode = server_cfg.chat_image_cicode if server_cfg is not None else False
        resolved_send = await _resolve_outbound_images(send, self.bot_id)
        action = encode_send(
            resolved_send,
            chat_image_cicode=chat_image_cicode,
            mc_version=self.cached_mc_version(),
        )
        if action is None:
            logger.debug(f"[MCAdapter] [{self.bot_id}] 无有效可下发内容，已跳过")
            return

        payload = build_request_json(action.api, action.data, None)
        try:
            await self.send_text(payload)
        except QueqiaoApiError as exc:
            logger.warning(f"[MCAdapter] [{self.bot_id}] 下发 {action.api} 失败: {exc.reason}")

    def _reply_empty_recall(self, send: MessageSend) -> None:
        if not send.echo or self._bot is None:
            return
        receipt = MessageReceive(
            bot_id=send.bot_id,
            bot_self_id=send.bot_self_id,
            content=[Message("recall_message_id", {"echo": send.echo, "id": None})],
        )
        self._bot.resolve_recall(receipt)


class SessionManager:
    def __init__(self, store: ConfigStore) -> None:
        self._store = store
        self._sessions: dict[str, ServerSession] = {}
        self._attach_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._forward_manager: object | None = None

    def _get_lock(self, bot_id: str) -> asyncio.Lock:
        lock = self._attach_locks.get(bot_id)
        if lock is None:
            lock = asyncio.Lock()
            self._attach_locks[bot_id] = lock
        return lock

    def is_connected(self, bot_id: str) -> bool:
        return bot_id in self._sessions

    def get_session(self, bot_id: str) -> ServerSession | None:
        return self._sessions[bot_id] if bot_id in self._sessions else None

    def get_cached_mc_version(self, bot_id: str) -> McVersion | None:
        session = self.get_session(bot_id)
        if session is not None:
            return session.cached_mc_version()
        return None

    def list_statuses(self, servers: list[ServerConfig]) -> list[ServerStatus]:
        return [
            ServerStatus(
                bot_id=srv.bot_id,
                server_name=srv.server_name,
                mode=srv.mode,
                enabled=srv.enabled,
                connected=srv.bot_id in self._sessions,
                chat_image_cicode=srv.chat_image_cicode,
            )
            for srv in servers
        ]

    async def attach_session(
        self,
        *,
        bot_id: str,
        server_name: str,
        mode: Literal["forward", "reverse"],
        sender: UnderlyingSender,
        closer: UnderlyingCloser,
        auth_token_snapshot: str = "",
    ) -> ServerSession:
        lock = self._get_lock(bot_id)
        async with lock:
            old = self._sessions[bot_id] if bot_id in self._sessions else None
            if old is not None:
                logger.info(f"[MCAdapter] [{bot_id}] 检测到重复连接，关闭旧底层连接")
                await old.close_for_replacement()

            session = ServerSession(
                bot_id=bot_id,
                server_name=server_name,
                mode=mode,
                sender=sender,
                closer=closer,
                config_getter=self._store.get,
                auth_token_snapshot=auth_token_snapshot,
            )
            self._sessions[bot_id] = session
            await session.attach_core()
            logger.success(f"[MCAdapter] [{bot_id}] ({mode}) 已建立会话: {server_name}")
            return session

    async def detach_session(self, session: ServerSession) -> None:
        lock = self._get_lock(session.bot_id)
        async with lock:
            current = self._sessions[session.bot_id] if session.bot_id in self._sessions else None
            if current is not session:
                return
            del self._sessions[session.bot_id]
            await session.detach_and_close()
            logger.warning(f"[MCAdapter] [{session.bot_id}] ({session.mode}) 会话已断开")

    async def close_reverse_session(self, bot_id: str) -> None:
        session = self.get_session(bot_id)
        if session is not None and session.mode == "reverse":
            await self.detach_session(session)

    async def send_request(
        self,
        bot_id: str,
        action: str,
        data: Mapping[str, object] | None = None,
        *,
        timeout: float | None = None,
    ) -> QueqiaoResponse:
        session = self.get_session(bot_id)
        if session is None:
            raise QueqiaoApiError(bot_id, action, "服务器未连接")
        effective_timeout = self._store.get().default_timeout if timeout is None else timeout
        if effective_timeout <= 0:
            raise QueqiaoApiError(bot_id, action, "timeout 必须大于 0")
        return await session.send_request(action, data, timeout=effective_timeout)

    def _ensure_forward_manager(self) -> "ForwardClientManager":
        from .forward import ForwardClientManager

        if not isinstance(self._forward_manager, ForwardClientManager):
            self._forward_manager = ForwardClientManager(self)
        return self._forward_manager

    async def apply_config(self, cfg: AdapterConfig) -> None:
        desired: dict[str, ServerConfig] = {srv.bot_id: srv for srv in cfg.servers}
        for bot_id, session in list(self._sessions.items()):
            target = desired[bot_id] if bot_id in desired else None
            if session.mode == "reverse":
                should_close = (
                    target is None
                    or not target.enabled
                    or target.mode != "reverse"
                    or target.server_name != session.server_name
                    or target.access_token != session.auth_token_snapshot
                )
                if should_close:
                    logger.info(f"[MCAdapter] [{bot_id}] 配置变更，关闭旧反向会话")
                    await self.detach_session(session)

        await self._ensure_forward_manager().sync_servers(cfg)

    async def start(self) -> None:
        await self._ensure_forward_manager().sync_servers(self._store.get())
        logger.info("[MCAdapter] 传输层已启动")

    async def stop(self) -> None:
        if self._forward_manager is not None:
            await self._ensure_forward_manager().stop_all()
        for session in list(self._sessions.values()):
            await self.detach_session(session)
        logger.info("[MCAdapter] 传输层已停止")


from typing import TYPE_CHECKING  # noqa: E402

if TYPE_CHECKING:
    from .forward import ForwardClientManager

session_manager = SessionManager(config_store)
