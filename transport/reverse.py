import hmac
import asyncio
from urllib.parse import unquote_plus

from fastapi import FastAPI, WebSocket
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocketDisconnect

from gsuid_core.logger import logger
from gsuid_core.shutdown import shutdown_event

from ..config import ConfigStore, validate_ws_path, parse_manual_mc_version
from .session import ServerSession, SessionManager


def _read_header(websocket: WebSocket, name: str) -> str:
    if name not in websocket.headers:
        return ""
    return websocket.headers[name]


def mount_reverse_routes(
    app: FastAPI,
    ws_path: str,
    manager: SessionManager,
    store: ConfigStore,
) -> None:
    normalized_path = validate_ws_path(ws_path)
    store.mounted_ws_path = normalized_path

    for route in app.routes:
        if isinstance(route, WebSocketRoute) and route.path == normalized_path:
            logger.debug(f"[MCAdapter] 反向 WS 路由已存在，跳过重复挂载: {normalized_path}")
            return

    async def reverse_ws_endpoint(websocket: WebSocket) -> None:
        raw_self_name = _read_header(websocket, "x-self-name")
        server_name = unquote_plus(raw_self_name).strip()
        if not server_name:
            logger.warning("[MCAdapter] 反向 WS 拒绝连接: 缺少 x-self-name")
            await websocket.close(code=1008, reason="Missing x-self-name")
            return

        origin = _read_header(websocket, "x-client-origin").strip()
        if origin.lower() == "gscore":
            logger.warning(f"[MCAdapter] 反向 WS 拒绝自环连接: server_name={server_name}")
            await websocket.close(code=1008, reason="Self-loop rejected")
            return

        server = store.find_reverse_server_by_name(server_name)
        if server is None:
            logger.warning(f"[MCAdapter] 反向 WS 拒绝未配置或已禁用服务器: server_name={server_name}")
            await websocket.close(code=1008, reason="Unknown or disabled server")
            return

        if server.access_token:
            auth_header = _read_header(websocket, "authorization")
            expected = f"Bearer {server.access_token}"
            if not hmac.compare_digest(auth_header.encode("utf-8"), expected.encode("utf-8")):
                logger.warning(f"[MCAdapter] [{server.bot_id}] 反向 WS 鉴权失败，已拒绝")
                await websocket.close(code=1008, reason="Unauthorized")
                return

        await websocket.accept()
        session: ServerSession | None = None

        async def _send_text(payload: str) -> None:
            await websocket.send_text(payload)

        async def _close_ws() -> None:
            await websocket.close(code=1000)

        try:
            session = await manager.attach_session(
                bot_id=server.bot_id,
                server_name=server.server_name,
                mode="reverse",
                sender=_send_text,
                closer=_close_ws,
                manual_mc_version=parse_manual_mc_version(server.mc_version),
                auth_token_snapshot=server.access_token,
            )

            while not shutdown_event.is_set():
                try:
                    event = await asyncio.wait_for(websocket.receive(), timeout=1.0)
                except TimeoutError:
                    continue
                event_type = event["type"]
                if event_type == "websocket.disconnect":
                    break
                if event_type != "websocket.receive":
                    continue
                if "text" in event and isinstance(event["text"], str):
                    await session.handle_incoming_text(event["text"])
                # Binary frames are silently ignored per QueQiao V2 spec.
        except WebSocketDisconnect:
            pass
        except (ConnectionResetError, ConnectionAbortedError):
            logger.debug(f"[MCAdapter] [{server.bot_id}] 反向 WS 连接被重置")
        finally:
            if session is not None:
                await manager.detach_session(session)

    app.add_api_websocket_route(normalized_path, reverse_ws_endpoint)
    logger.info(f"[MCAdapter] 已挂载反向 WS 路由: {normalized_path}")
