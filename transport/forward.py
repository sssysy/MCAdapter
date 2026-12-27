import asyncio
from urllib.parse import quote_plus

from websockets.exceptions import InvalidURI, ConnectionClosed, InvalidHandshake
from websockets.asyncio.client import connect as ws_connect

from gsuid_core.logger import logger
from gsuid_core.shutdown import shutdown_event

from ..config import ServerConfig, AdapterConfig, parse_manual_mc_version
from .session import ServerSession, SessionManager


class ForwardClientManager:
    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._specs: dict[str, tuple[ServerConfig, float, int]] = {}

    async def sync_servers(self, cfg: AdapterConfig) -> None:
        desired: dict[str, tuple[ServerConfig, float, int]] = {
            srv.bot_id: (srv, cfg.reconnect_interval, cfg.reconnect_max_times)
            for srv in cfg.servers
            if srv.enabled and srv.mode == "forward"
        }

        to_stop: list[asyncio.Task[None]] = []
        for bot_id, task in list(self._tasks.items()):
            prev_spec = self._specs[bot_id] if bot_id in self._specs else None
            next_spec = desired[bot_id] if bot_id in desired else None
            if next_spec is not None and prev_spec == next_spec and not task.done():
                continue
            self._tasks.pop(bot_id, None)
            self._specs.pop(bot_id, None)
            if not task.done():
                task.cancel()
                to_stop.append(task)

        if to_stop:
            await asyncio.gather(*to_stop, return_exceptions=True)

        for bot_id, spec in desired.items():
            if bot_id in self._tasks:
                continue
            srv, interval, max_times = spec
            self._specs[bot_id] = spec
            self._tasks[bot_id] = asyncio.create_task(
                self._run_server(srv, interval, max_times),
                name=f"MCAdapter.forward.{bot_id}",
            )
            logger.info(f"[MCAdapter] [{bot_id}] 启动正向 WS 客户端: {srv.ws_url}")

    async def stop_all(self) -> None:
        tasks = list(self._tasks.values())
        self._tasks.clear()
        self._specs.clear()
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _run_server(
        self,
        server: ServerConfig,
        reconnect_interval: float,
        reconnect_max_times: int,
    ) -> None:
        headers: dict[str, str] = {
            "x-self-name": quote_plus(server.server_name),
            "x-client-origin": "gscore",
        }
        if server.access_token:
            headers["Authorization"] = f"Bearer {server.access_token}"

        attempt = 0
        while not shutdown_event.is_set():
            session: ServerSession | None = None
            try:
                async with ws_connect(
                    server.ws_url,
                    additional_headers=headers,
                    ping_interval=60,
                    ping_timeout=60,
                    max_size=2**26,
                ) as conn:
                    attempt = 0

                    async def _send_text(payload: str) -> None:
                        await conn.send(payload)

                    async def _close_ws() -> None:
                        await conn.close(code=1000)

                    session = await self._manager.attach_session(
                        bot_id=server.bot_id,
                        server_name=server.server_name,
                        mode="forward",
                        sender=_send_text,
                        closer=_close_ws,
                        manual_mc_version=parse_manual_mc_version(server.mc_version),
                    )

                    async for frame in conn:
                        if shutdown_event.is_set():
                            break
                        if isinstance(frame, str):
                            await session.handle_incoming_text(frame)
                        # Binary frames are silently ignored per QueQiao V2 spec.
            except asyncio.CancelledError:
                raise
            except (OSError, InvalidURI, InvalidHandshake, ConnectionClosed, TimeoutError) as exc:
                logger.warning(f"[MCAdapter] [{server.bot_id}] 正向 WS 连接异常: {exc}")
            finally:
                if session is not None:
                    await self._manager.detach_session(session)

            if shutdown_event.is_set():
                break

            delay = min(max(reconnect_interval * (2 ** min(attempt, 10)), 1.0), 60.0)
            attempt += 1
            if reconnect_max_times > 0 and attempt > reconnect_max_times:
                logger.error(f"[MCAdapter] [{server.bot_id}] 正向 WS 重连已达上限 ({reconnect_max_times} 次)，停止")
                break

            logger.info(f"[MCAdapter] [{server.bot_id}] {delay:.1f}s 后重连正向 WS (第 {attempt} 次)")
            try:
                await asyncio.wait_for(shutdown_event.wait(), timeout=delay)
                break
            except TimeoutError:
                continue
