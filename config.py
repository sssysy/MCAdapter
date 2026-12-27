import os
import json
import asyncio
from typing import Literal
from pathlib import Path
from dataclasses import field, dataclass
from urllib.parse import urlsplit

import aiofiles
import aiofiles.os

from gsuid_core.logger import logger
from gsuid_core.data_store import get_res_path

from .protocol.models import McVersion

ServerMode = Literal["forward", "reverse"]

_DEFAULT_WS_PATH = "/minecraft/ws"
_DEFAULT_TIMEOUT = 8.0
_DEFAULT_RECONNECT_INTERVAL = 5.0
_DEFAULT_RECONNECT_MAX_TIMES = 0


@dataclass(frozen=True)
class ServerConfig:
    bot_id: str
    mode: ServerMode
    server_name: str
    ws_url: str = ""
    access_token: str = ""
    enabled: bool = True
    mc_version: str = ""


@dataclass(frozen=True)
class AdapterConfig:
    default_timeout: float = _DEFAULT_TIMEOUT
    ws_path: str = _DEFAULT_WS_PATH
    chat_image_cicode: bool = False
    reconnect_interval: float = _DEFAULT_RECONNECT_INTERVAL
    reconnect_max_times: int = _DEFAULT_RECONNECT_MAX_TIMES
    servers: list[ServerConfig] = field(default_factory=list)


def validate_ws_url(ws_url: str) -> str:
    cleaned = ws_url.strip()
    if not cleaned:
        raise ValueError("ws_url 不能为空")
    parsed = urlsplit(cleaned)
    if parsed.scheme not in ("ws", "wss"):
        raise ValueError("ws_url 必须使用 ws:// 或 wss:// 协议")
    if not parsed.hostname:
        raise ValueError("ws_url 缺少有效的主机名")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("ws_url 端口无效") from exc
    return cleaned


def validate_ws_path(ws_path: str) -> str:
    cleaned = ws_path.strip()
    if not cleaned or not cleaned.startswith("/"):
        raise ValueError("ws_path 必须以 / 开头")
    if len(cleaned) > 1 and cleaned.endswith("/"):
        cleaned = cleaned.rstrip("/")
    return cleaned


def parse_manual_mc_version(mc_version: str) -> McVersion | None:
    cleaned = mc_version.strip()
    if not cleaned:
        return None
    parts = cleaned.split(".")
    if len(parts) not in (2, 3) or not all(part.isdigit() for part in parts):
        raise ValueError("mc_version 格式必须为 x.y 或 x.y.z")
    major = int(parts[0])
    minor = int(parts[1])
    patch = int(parts[2]) if len(parts) == 3 else 0
    return (major, minor, patch)


def validate_mc_version(mc_version: str) -> str:
    cleaned = mc_version.strip()
    if not cleaned:
        return ""
    _ = parse_manual_mc_version(cleaned)
    return cleaned


def validate_server_config(
    server: ServerConfig,
    *,
    existing_ids: set[str] | None = None,
) -> ServerConfig:
    bot_id = server.bot_id.strip()
    if not bot_id:
        raise ValueError("bot_id 不能为空")
    if ":" in bot_id:
        raise ValueError("bot_id 不能包含冒号 ':'")
    if any(ch.isspace() for ch in bot_id):
        raise ValueError("bot_id 不能包含空白字符")
    if existing_ids is not None and bot_id in existing_ids:
        raise ValueError(f"bot_id '{bot_id}' 已存在")

    if server.mode not in ("forward", "reverse"):
        raise ValueError("mode 必须为 forward 或 reverse")

    server_name = server.server_name.strip()
    if not server_name:
        raise ValueError("server_name 不能为空")

    ws_url = server.ws_url.strip()
    if server.mode == "forward":
        ws_url = validate_ws_url(ws_url)
    elif ws_url:
        ws_url = validate_ws_url(ws_url)

    mc_version = validate_mc_version(server.mc_version)
    return ServerConfig(
        bot_id=bot_id,
        mode=server.mode,
        server_name=server_name,
        ws_url=ws_url,
        access_token=server.access_token.strip(),
        enabled=bool(server.enabled),
        mc_version=mc_version,
    )


def _read_float(mapping: dict[str, object], key: str, default: float) -> float:
    if key not in mapping:
        return default
    raw = mapping[key]
    if isinstance(raw, bool):
        return default
    if isinstance(raw, (int, float)):
        return float(raw)
    return default


def _read_int(mapping: dict[str, object], key: str, default: int) -> int:
    if key not in mapping:
        return default
    raw = mapping[key]
    if isinstance(raw, bool):
        return default
    if isinstance(raw, int):
        return raw
    return default


def _read_bool(mapping: dict[str, object], key: str, default: bool) -> bool:
    if key not in mapping:
        return default
    raw = mapping[key]
    return raw if isinstance(raw, bool) else default


def _read_str(mapping: dict[str, object], key: str, default: str) -> str:
    if key not in mapping:
        return default
    raw = mapping[key]
    return raw if isinstance(raw, str) else default


def _parse_server_entry(raw: object, existing_ids: set[str]) -> ServerConfig | None:
    if not isinstance(raw, dict):
        logger.warning("[MCAdapter] 跳过非对象的服务器配置条目")
        return None
    mode_raw = _read_str(raw, "mode", "")
    if mode_raw == "forward":
        mode: ServerMode = "forward"
    elif mode_raw == "reverse":
        mode = "reverse"
    else:
        logger.warning(f"[MCAdapter] 跳过无效 mode 的服务器配置: {mode_raw!r}")
        return None
    candidate = ServerConfig(
        bot_id=_read_str(raw, "bot_id", ""),
        mode=mode,
        server_name=_read_str(raw, "server_name", ""),
        ws_url=_read_str(raw, "ws_url", ""),
        access_token=_read_str(raw, "access_token", ""),
        enabled=_read_bool(raw, "enabled", True),
        mc_version=_read_str(raw, "mc_version", ""),
    )
    try:
        return validate_server_config(candidate, existing_ids=existing_ids)
    except ValueError as exc:
        logger.warning(f"[MCAdapter] 跳过无效服务器配置 ({candidate.bot_id or 'unknown'}): {exc}")
        return None


def _parse_adapter_config(raw: object) -> AdapterConfig:
    if not isinstance(raw, dict):
        logger.warning("[MCAdapter] 配置文件根节点非对象，使用默认配置")
        return AdapterConfig()

    default_timeout = _read_float(raw, "default_timeout", _DEFAULT_TIMEOUT)
    if default_timeout <= 0:
        default_timeout = _DEFAULT_TIMEOUT

    ws_path_raw = _read_str(raw, "ws_path", _DEFAULT_WS_PATH)
    try:
        ws_path = validate_ws_path(ws_path_raw)
    except ValueError:
        logger.warning(f"[MCAdapter] ws_path 无效，回退至默认值 {_DEFAULT_WS_PATH}")
        ws_path = _DEFAULT_WS_PATH

    reconnect_interval = _read_float(raw, "reconnect_interval", _DEFAULT_RECONNECT_INTERVAL)
    if reconnect_interval < 1.0:
        reconnect_interval = 1.0

    reconnect_max_times = _read_int(raw, "reconnect_max_times", _DEFAULT_RECONNECT_MAX_TIMES)
    if reconnect_max_times < 0:
        reconnect_max_times = 0

    servers: list[ServerConfig] = []
    seen_ids: set[str] = set()
    if "servers" in raw and isinstance(raw["servers"], list):
        for item in raw["servers"]:
            parsed = _parse_server_entry(item, seen_ids)
            if parsed is not None:
                seen_ids.add(parsed.bot_id)
                servers.append(parsed)

    return AdapterConfig(
        default_timeout=default_timeout,
        ws_path=ws_path,
        chat_image_cicode=_read_bool(raw, "chat_image_cicode", False),
        reconnect_interval=reconnect_interval,
        reconnect_max_times=reconnect_max_times,
        servers=servers,
    )


def _serialize_config(cfg: AdapterConfig) -> str:
    payload: dict[str, object] = {
        "default_timeout": cfg.default_timeout,
        "ws_path": cfg.ws_path,
        "chat_image_cicode": cfg.chat_image_cicode,
        "reconnect_interval": cfg.reconnect_interval,
        "reconnect_max_times": cfg.reconnect_max_times,
        "servers": [
            {
                "bot_id": srv.bot_id,
                "mode": srv.mode,
                "server_name": srv.server_name,
                "ws_url": srv.ws_url,
                "access_token": srv.access_token,
                "enabled": srv.enabled,
                "mc_version": srv.mc_version,
            }
            for srv in cfg.servers
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _clone_config(cfg: AdapterConfig) -> AdapterConfig:
    return AdapterConfig(
        default_timeout=cfg.default_timeout,
        ws_path=cfg.ws_path,
        chat_image_cicode=cfg.chat_image_cicode,
        reconnect_interval=cfg.reconnect_interval,
        reconnect_max_times=cfg.reconnect_max_times,
        servers=list(cfg.servers),
    )


class ConfigStore:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path if path is not None else get_res_path("MCAdapter") / "config.json"
        self._config = AdapterConfig()
        self._lock = asyncio.Lock()
        self.mounted_ws_path: str = _DEFAULT_WS_PATH

    @property
    def path(self) -> Path:
        return self._path

    def load_ws_path_for_mount(self) -> str:
        # Import-time only (before loop starts) so WS route binds to config path.
        if not self._path.exists():
            return _DEFAULT_WS_PATH
        try:
            raw_text = self._path.read_text(encoding="utf-8")
            parsed = json.loads(raw_text)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            logger.warning(f"[MCAdapter] 启动读取 ws_path 失败，使用默认值: {exc}")
            return _DEFAULT_WS_PATH
        if isinstance(parsed, dict):
            raw_path = _read_str(parsed, "ws_path", _DEFAULT_WS_PATH)
            try:
                return validate_ws_path(raw_path)
            except ValueError:
                pass
        return _DEFAULT_WS_PATH

    async def load(self) -> AdapterConfig:
        async with self._lock:
            if not self._path.exists():
                self._config = AdapterConfig()
                await self._write_atomic(self._config)
                return _clone_config(self._config)
            try:
                async with aiofiles.open(self._path, "r", encoding="utf-8") as fh:
                    raw_text = await fh.read()
                parsed = json.loads(raw_text)
            except (json.JSONDecodeError, ValueError) as exc:
                logger.warning(f"[MCAdapter] 解析 config.json 失败，保持当前配置: {exc}")
                return _clone_config(self._config)
            self._config = _parse_adapter_config(parsed)
            return _clone_config(self._config)

    async def save(self, cfg: AdapterConfig | None = None) -> AdapterConfig:
        async with self._lock:
            target = _clone_config(cfg) if cfg is not None else _clone_config(self._config)
            await self._write_atomic(target)
            self._config = target
            return _clone_config(self._config)

    async def _write_atomic(self, cfg: AdapterConfig) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._path.parent / f"{self._path.name}.{os.getpid()}.tmp"
        serialized = _serialize_config(cfg)
        async with aiofiles.open(tmp_path, "w", encoding="utf-8") as fh:
            await fh.write(serialized)
        await aiofiles.os.replace(tmp_path, self._path)

    def get(self) -> AdapterConfig:
        return _clone_config(self._config)

    def get_server(self, bot_id: str) -> ServerConfig | None:
        for srv in self._config.servers:
            if srv.bot_id == bot_id:
                return srv
        return None

    def find_reverse_server_by_name(self, server_name: str) -> ServerConfig | None:
        for srv in self._config.servers:
            if srv.enabled and srv.mode == "reverse" and srv.server_name == server_name:
                return srv
        return None

    async def add_server(self, server: ServerConfig) -> ServerConfig:
        async with self._lock:
            existing_ids = {srv.bot_id for srv in self._config.servers}
            validated = validate_server_config(server, existing_ids=existing_ids)
            updated = _clone_config(self._config)
            updated.servers.append(validated)
            await self._write_atomic(updated)
            self._config = updated
            return validated

    async def update_server(
        self,
        bot_id: str,
        *,
        mode: ServerMode | None = None,
        server_name: str | None = None,
        ws_url: str | None = None,
        access_token: str | None = None,
        enabled: bool | None = None,
        mc_version: str | None = None,
    ) -> ServerConfig:
        async with self._lock:
            index = -1
            for idx, srv in enumerate(self._config.servers):
                if srv.bot_id == bot_id:
                    index = idx
                    break
            if index < 0:
                raise ValueError(f"未找到服务器 '{bot_id}'")

            current = self._config.servers[index]
            candidate = ServerConfig(
                bot_id=current.bot_id,
                mode=current.mode if mode is None else mode,
                server_name=current.server_name if server_name is None else server_name,
                ws_url=current.ws_url if ws_url is None else ws_url,
                access_token=current.access_token if access_token is None else access_token,
                enabled=current.enabled if enabled is None else enabled,
                mc_version=current.mc_version if mc_version is None else mc_version,
            )
            validated = validate_server_config(candidate)
            updated = _clone_config(self._config)
            updated.servers[index] = validated
            await self._write_atomic(updated)
            self._config = updated
            return validated

    async def remove_server(self, bot_id: str) -> ServerConfig:
        async with self._lock:
            index = -1
            for idx, srv in enumerate(self._config.servers):
                if srv.bot_id == bot_id:
                    index = idx
                    break
            if index < 0:
                raise ValueError(f"未找到服务器 '{bot_id}'")

            updated = _clone_config(self._config)
            removed = updated.servers.pop(index)
            await self._write_atomic(updated)
            self._config = updated
            return removed

    async def set_server_enabled(self, bot_id: str, enabled: bool) -> ServerConfig:
        return await self.update_server(bot_id, enabled=enabled)


config_store = ConfigStore()
