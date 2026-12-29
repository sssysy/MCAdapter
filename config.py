import asyncio
from typing import Literal
from pathlib import Path
from dataclasses import field, dataclass
from urllib.parse import urlsplit

from gsuid_core.logger import logger
from gsuid_core.data_store import get_res_path
from gsuid_core.utils.plugins_config.models import (
    GSC,
    ButtonState,
    GsIntConfig,
    GsStrConfig,
    GsBoolConfig,
    GsFloatConfig,
    GsButtonConfig,
    ButtonStatusField,
    GsRepeatGroupConfig,
)
from gsuid_core.utils.plugins_config.gs_config import StringConfig

ServerMode = Literal["forward", "reverse"]
ImageUploadMode = Literal["none", "local", "remote"]

_DEFAULT_WS_PATH = "/minecraft/ws"
_DEFAULT_BOT_SELF_ID = "bot"
_DEFAULT_TIMEOUT = 8.0
_DEFAULT_RECONNECT_INTERVAL = 5.0
_DEFAULT_RECONNECT_MAX_TIMES = 0

APPLY_BUTTON_ENDPOINT = "/api/mcadapter/apply"

CONFIG_DEFAULT: dict[str, GSC] = {
    "ws_path": GsStrConfig(
        title="反向 WS 路径",
        desc="反向 WebSocket 精确路径（修改后需重启 GsCore 生效）",
        data=_DEFAULT_WS_PATH,
    ),
    "bot_self_id": GsStrConfig(
        title="机器人自身 ID",
        desc="写入入站事件 bot_self_id，用于识别 @机器人；留空或含空白时回退为 bot",
        data=_DEFAULT_BOT_SELF_ID,
    ),
    "default_timeout": GsFloatConfig(
        title="请求超时(秒)",
        desc="API 请求等待 echo 响应的默认超时时间",
        data=_DEFAULT_TIMEOUT,
        min_value=1.0,
        max_value=120.0,
    ),
    "image_upload_mode": GsStrConfig(
        title="图片转链接发送方式",
        desc="请在框架设置中开启图片转链接功能，并回到这里选择发送方式。未开启将自动降级为文本",
        data="none",
        options=["none", "local", "remote"],
    ),
    "reconnect_interval": GsFloatConfig(
        title="正向重连间隔(秒)",
        desc="正向 WebSocket 指数退避重连基准间隔",
        data=_DEFAULT_RECONNECT_INTERVAL,
        min_value=1.0,
        max_value=60.0,
    ),
    "reconnect_max_times": GsIntConfig(
        title="正向最大重连次数",
        desc="0 表示无限重连",
        data=_DEFAULT_RECONNECT_MAX_TIMES,
        max_value=1000,
    ),
    "reverse_servers": GsRepeatGroupConfig(
        title="反向 WS 服务器列表",
        desc="MC 主动连接 Core（使用上方 ws_path）；保存后点击下方「应用并重载连接」生效",
        data=[],
        template={
            "bot_id": GsStrConfig(
                title="Bot ID",
                desc="全局唯一标识，禁含冒号与空白字符",
                data="",
            ),
            "server_name": GsStrConfig(
                title="服务器名",
                desc="须与鹊桥 config.yml 的 server_name 一致",
                data="",
            ),
            "access_token": GsStrConfig(
                title="访问令牌",
                desc="留空不校验；敏感信息前端自动脱敏",
                data="",
                secret=True,
            ),
            "chat_image_cicode": GsBoolConfig(
                title="图片转为 CICode",
                desc="开启后该服出站 HTTP(S) 图片转为 ChatImage CICode；关闭时发送可点击 [图片]",
                data=False,
            ),
            "enabled": GsBoolConfig(
                title="启用",
                desc="是否启用该服务器连接",
                data=True,
            ),
        },
    ),
    "forward_servers": GsRepeatGroupConfig(
        title="正向 WS 服务器列表",
        desc="Core 主动连接 MC（需填写 ws:// 或 wss:// 地址）；保存后点击下方「应用并重载连接」生效",
        data=[],
        template={
            "bot_id": GsStrConfig(
                title="Bot ID",
                desc="全局唯一标识，禁含冒号与空白字符",
                data="",
            ),
            "server_name": GsStrConfig(
                title="服务器名",
                desc="须与鹊桥 config.yml 的 server_name 一致",
                data="",
            ),
            "ws_url": GsStrConfig(
                title="正向 WS 地址",
                desc="必填，须以 ws:// 或 wss:// 开头",
                data="",
            ),
            "access_token": GsStrConfig(
                title="访问令牌",
                desc="留空不发送 Bearer Token；敏感信息前端自动脱敏",
                data="",
                secret=True,
            ),
            "chat_image_cicode": GsBoolConfig(
                title="图片转为 CICode",
                desc="开启后该服出站 HTTP(S) 图片转为 ChatImage CICode；关闭时发送可点击 [图片]",
                data=False,
            ),
            "enabled": GsBoolConfig(
                title="启用",
                desc="是否启用该服务器连接",
                data=True,
            ),
        },
    ),
    "apply_config": GsButtonConfig(
        title="应用配置",
        desc="保存上方配置后点击此按钮，立即校验并热启停正向/反向连接",
        data=ButtonState(),
        endpoint=APPLY_BUTTON_ENDPOINT,
        label="应用并重载连接",
        status_fields=[
            ButtonStatusField(key="enabled", label="启用数"),
            ButtonStatusField(key="connected", label="已连接"),
            ButtonStatusField(key="skipped", label="跳过异常"),
        ],
    ),
}

mcadapter_config = StringConfig(
    "MCAdapter",
    get_res_path("MCAdapter") / "config.json",
    CONFIG_DEFAULT,
)


@dataclass(frozen=True)
class ServerConfig:
    bot_id: str
    mode: ServerMode
    server_name: str
    ws_url: str = ""
    access_token: str = ""
    chat_image_cicode: bool = False
    enabled: bool = True


@dataclass(frozen=True)
class AdapterConfig:
    default_timeout: float = _DEFAULT_TIMEOUT
    ws_path: str = _DEFAULT_WS_PATH
    bot_self_id: str = _DEFAULT_BOT_SELF_ID
    image_upload_mode: ImageUploadMode = "none"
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

    return ServerConfig(
        bot_id=bot_id,
        mode=server.mode,
        server_name=server_name,
        ws_url=ws_url,
        access_token=server.access_token.strip(),
        chat_image_cicode=bool(server.chat_image_cicode),
        enabled=bool(server.enabled),
    )


def _read_group_str(row: dict[str, GSC], key: str, default: str = "") -> str:
    if key not in row:
        return default
    field_item = row[key]
    if isinstance(field_item, GsStrConfig):
        return field_item.data
    return default


def _read_group_bool(row: dict[str, GSC], key: str, default: bool = True) -> bool:
    if key not in row:
        return default
    field_item = row[key]
    if isinstance(field_item, GsBoolConfig):
        return field_item.data
    return default


def _read_str_cfg(cfg: StringConfig, key: str, default: str) -> str:
    item = cfg.get_config(key)
    return item.data if isinstance(item, GsStrConfig) else default


def _read_float_cfg(cfg: StringConfig, key: str, default: float) -> float:
    item = cfg.get_config(key)
    if isinstance(item, GsFloatConfig) and not isinstance(item.data, bool):
        return float(item.data)
    return default


def _read_int_cfg(cfg: StringConfig, key: str, default: int) -> int:
    item = cfg.get_config(key)
    if isinstance(item, GsIntConfig) and not isinstance(item.data, bool):
        return item.data
    return default


def _parse_group_servers(
    cfg: StringConfig,
    key: str,
    mode: ServerMode,
    seen_ids: set[str],
) -> tuple[list[ServerConfig], list[str]]:
    raw_group = cfg.get_config(key)
    if not isinstance(raw_group, GsRepeatGroupConfig):
        return [], []

    group_label = "反向" if mode == "reverse" else "正向"
    servers: list[ServerConfig] = []
    errors: list[str] = []
    for index, row in enumerate(raw_group.data, start=1):
        if not isinstance(row, dict):
            errors.append(f"{group_label}第 {index} 条配置格式无效")
            continue
        candidate = ServerConfig(
            bot_id=_read_group_str(row, "bot_id", ""),
            mode=mode,
            server_name=_read_group_str(row, "server_name", ""),
            ws_url=_read_group_str(row, "ws_url", "") if mode == "forward" else "",
            access_token=_read_group_str(row, "access_token", ""),
            chat_image_cicode=_read_group_bool(row, "chat_image_cicode", False),
            enabled=_read_group_bool(row, "enabled", True),
        )
        try:
            validated = validate_server_config(candidate, existing_ids=seen_ids)
        except ValueError as exc:
            label = candidate.bot_id.strip() or f"{group_label}第 {index} 条"
            errors.append(f"{label}: {exc}")
            logger.warning(f"[MCAdapter] 跳过无效{group_label}服务器配置 ({label}): {exc}")
            continue
        seen_ids.add(validated.bot_id)
        servers.append(validated)
    return servers, errors


def _read_adapter_config(cfg: StringConfig) -> tuple[AdapterConfig, list[str]]:
    errors: list[str] = []

    default_timeout = _read_float_cfg(cfg, "default_timeout", _DEFAULT_TIMEOUT)
    if default_timeout <= 0:
        default_timeout = _DEFAULT_TIMEOUT

    ws_path_raw = _read_str_cfg(cfg, "ws_path", _DEFAULT_WS_PATH)
    try:
        ws_path = validate_ws_path(ws_path_raw)
    except ValueError:
        errors.append(f"ws_path 无效，已回退为 {_DEFAULT_WS_PATH}")
        logger.warning(f"[MCAdapter] ws_path 无效，回退至默认值 {_DEFAULT_WS_PATH}")
        ws_path = _DEFAULT_WS_PATH

    bot_self_id = _read_str_cfg(cfg, "bot_self_id", _DEFAULT_BOT_SELF_ID).strip()
    if not bot_self_id or any(ch.isspace() for ch in bot_self_id):
        errors.append(f"bot_self_id 无效，已回退为 {_DEFAULT_BOT_SELF_ID}")
        logger.warning(f"[MCAdapter] bot_self_id 无效，回退至默认值 {_DEFAULT_BOT_SELF_ID}")
        bot_self_id = _DEFAULT_BOT_SELF_ID

    reconnect_interval = _read_float_cfg(cfg, "reconnect_interval", _DEFAULT_RECONNECT_INTERVAL)
    if reconnect_interval < 1.0:
        reconnect_interval = 1.0

    reconnect_max_times = _read_int_cfg(cfg, "reconnect_max_times", _DEFAULT_RECONNECT_MAX_TIMES)
    if reconnect_max_times < 0:
        reconnect_max_times = 0

    raw_upload_mode = _read_str_cfg(cfg, "image_upload_mode", "none")
    image_upload_mode: ImageUploadMode
    if raw_upload_mode == "local":
        image_upload_mode = "local"
    elif raw_upload_mode == "remote":
        image_upload_mode = "remote"
    elif raw_upload_mode == "none":
        image_upload_mode = "none"
    else:
        errors.append("image_upload_mode 无效，已回退为 none")
        logger.warning("[MCAdapter] image_upload_mode 无效，回退至默认值 none")
        image_upload_mode = "none"

    seen_ids: set[str] = set()
    reverse_servers, reverse_errors = _parse_group_servers(cfg, "reverse_servers", "reverse", seen_ids)
    forward_servers, forward_errors = _parse_group_servers(cfg, "forward_servers", "forward", seen_ids)
    errors.extend(reverse_errors)
    errors.extend(forward_errors)
    return (
        AdapterConfig(
            default_timeout=default_timeout,
            ws_path=ws_path,
            bot_self_id=bot_self_id,
            image_upload_mode=image_upload_mode,
            reconnect_interval=reconnect_interval,
            reconnect_max_times=reconnect_max_times,
            servers=[*reverse_servers, *forward_servers],
        ),
        errors,
    )


def _clone_config(cfg: AdapterConfig) -> AdapterConfig:
    return AdapterConfig(
        default_timeout=cfg.default_timeout,
        ws_path=cfg.ws_path,
        bot_self_id=cfg.bot_self_id,
        image_upload_mode=cfg.image_upload_mode,
        reconnect_interval=cfg.reconnect_interval,
        reconnect_max_times=cfg.reconnect_max_times,
        servers=list(cfg.servers),
    )


class ConfigStore:
    def __init__(self, cfg: StringConfig) -> None:
        self._cfg = cfg
        self._config = AdapterConfig()
        self._last_errors: list[str] = []
        self._lock = asyncio.Lock()
        self.mounted_ws_path: str = _DEFAULT_WS_PATH

    @property
    def path(self) -> Path:
        return Path(self._cfg.config_path)

    @property
    def last_errors(self) -> list[str]:
        return list(self._last_errors)

    def load_ws_path_for_mount(self) -> str:
        ws_path_raw = _read_str_cfg(self._cfg, "ws_path", _DEFAULT_WS_PATH)
        try:
            return validate_ws_path(ws_path_raw)
        except ValueError:
            logger.warning(f"[MCAdapter] 启动读取 ws_path 无效，使用默认值 {_DEFAULT_WS_PATH}")
            return _DEFAULT_WS_PATH

    def load_from_memory(self) -> AdapterConfig:
        parsed, errors = _read_adapter_config(self._cfg)
        self._config = parsed
        self._last_errors = errors
        return _clone_config(self._config)

    async def load(self, *, reload_disk: bool = False) -> AdapterConfig:
        async with self._lock:
            if reload_disk:
                self._cfg.update_config()
            return self.load_from_memory()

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


config_store = ConfigStore(mcadapter_config)
