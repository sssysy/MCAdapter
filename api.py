from collections.abc import Mapping

from .config import config_store
from .protocol.codec import (
    normalize_message,
    parse_rcon_output,
    is_response_failed,
    is_private_msg_player_not_found,
)
from .protocol.models import MessageInput, ServerStatus, QueqiaoResponse
from .transport.session import QueqiaoApiError, session_manager

_MAX_TITLE_TICKS = 72000
_MAX_RCON_BYTES = 1446


def _validate_bot_id(bot_id: str, action: str) -> str:
    if not bot_id or not bot_id.strip() or ":" in bot_id:
        raise QueqiaoApiError(bot_id, action, "bot_id 不能为空且不能包含冒号")
    return bot_id


def _normalize_optional(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def _validate_title_ticks(bot_id: str, field_name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise QueqiaoApiError(bot_id, "send_title", f"{field_name} 必须为整数")
    if value < 0 or value > _MAX_TITLE_TICKS:
        raise QueqiaoApiError(
            bot_id,
            "send_title",
            f"{field_name} 必须在 0 到 {_MAX_TITLE_TICKS} ticks 之间",
        )


def _encode_message(bot_id: str, action: str, message: MessageInput) -> object:
    mc_version = session_manager.get_cached_mc_version(bot_id)
    try:
        return normalize_message(message, mc_version=mc_version)
    except ValueError as exc:
        raise QueqiaoApiError(bot_id, action, str(exc)) from exc


class QueqiaoAPI:
    def is_connected(self, bot_id: str) -> bool:
        return session_manager.is_connected(bot_id)

    def list_servers(self) -> list[ServerStatus]:
        return session_manager.list_statuses(config_store.get().servers)

    async def call(
        self,
        bot_id: str,
        action: str,
        data: Mapping[str, object] | None = None,
        *,
        timeout: float | None = None,
    ) -> QueqiaoResponse:
        target_bot_id = _validate_bot_id(bot_id, action)
        if not action or not action.strip():
            raise QueqiaoApiError(target_bot_id, action, "action 不能为空")
        resp = await session_manager.send_request(target_bot_id, action, data, timeout=timeout)
        if is_response_failed(resp):
            reason = resp.message if resp.message else "请求失败"
            raise QueqiaoApiError(
                target_bot_id,
                action,
                reason,
                code=resp.code,
                response=resp,
            )
        return resp

    async def broadcast(
        self,
        bot_id: str,
        message: MessageInput,
        *,
        timeout: float | None = None,
    ) -> QueqiaoResponse:
        target_bot_id = _validate_bot_id(bot_id, "broadcast")
        payload: dict[str, object] = {"message": _encode_message(target_bot_id, "broadcast", message)}
        return await self.call(target_bot_id, "broadcast", payload, timeout=timeout)

    async def send_title(
        self,
        bot_id: str,
        title: MessageInput | None = None,
        subtitle: MessageInput | None = None,
        *,
        fade_in: int = 20,
        stay: int = 70,
        fade_out: int = 20,
        timeout: float | None = None,
    ) -> QueqiaoResponse:
        target_bot_id = _validate_bot_id(bot_id, "send_title")
        if title is None and subtitle is None:
            raise QueqiaoApiError(target_bot_id, "send_title", "title 与 subtitle 至少要提供一个")
        _validate_title_ticks(target_bot_id, "fade_in", fade_in)
        _validate_title_ticks(target_bot_id, "stay", stay)
        _validate_title_ticks(target_bot_id, "fade_out", fade_out)

        payload: dict[str, object] = {
            "fade_in": fade_in,
            "stay": stay,
            "fade_out": fade_out,
        }
        if title is not None:
            payload["title"] = _encode_message(target_bot_id, "send_title", title)
        if subtitle is not None:
            payload["subtitle"] = _encode_message(target_bot_id, "send_title", subtitle)
        return await self.call(target_bot_id, "send_title", payload, timeout=timeout)

    async def send_actionbar(
        self,
        bot_id: str,
        message: MessageInput,
        *,
        timeout: float | None = None,
    ) -> QueqiaoResponse:
        target_bot_id = _validate_bot_id(bot_id, "send_actionbar")
        payload: dict[str, object] = {"message": _encode_message(target_bot_id, "send_actionbar", message)}
        return await self.call(target_bot_id, "send_actionbar", payload, timeout=timeout)

    async def send_private_msg(
        self,
        bot_id: str,
        message: MessageInput,
        *,
        uuid: str | None = None,
        nickname: str | None = None,
        timeout: float | None = None,
    ) -> QueqiaoResponse:
        target_bot_id = _validate_bot_id(bot_id, "send_private_msg")
        norm_uuid = _normalize_optional(uuid)
        norm_nickname = _normalize_optional(nickname)
        if norm_uuid is None and norm_nickname is None:
            raise QueqiaoApiError(
                target_bot_id,
                "send_private_msg",
                "uuid 与 nickname 至少要提供一个",
            )

        payload: dict[str, object] = {
            "message": _encode_message(target_bot_id, "send_private_msg", message),
        }
        if norm_uuid is not None:
            payload["uuid"] = norm_uuid
        else:
            payload["nickname"] = norm_nickname

        resp = await self.call(target_bot_id, "send_private_msg", payload, timeout=timeout)
        if is_private_msg_player_not_found(resp):
            raise QueqiaoApiError(
                target_bot_id,
                "send_private_msg",
                "目标玩家不在线",
                code=resp.code,
                response=resp,
            )
        return resp

    async def send_rcon_command(
        self,
        bot_id: str,
        command: str,
        *,
        timeout: float | None = None,
    ) -> str:
        target_bot_id = _validate_bot_id(bot_id, "send_rcon_command")
        if not command or not command.strip():
            raise QueqiaoApiError(target_bot_id, "send_rcon_command", "RCON 命令不能为空")
        if len(command.encode("utf-8")) > _MAX_RCON_BYTES:
            raise QueqiaoApiError(
                target_bot_id,
                "send_rcon_command",
                f"RCON 命令超过 {_MAX_RCON_BYTES} UTF-8 字节上限",
            )
        resp = await self.call(
            target_bot_id,
            "send_rcon_command",
            {"command": command},
            timeout=timeout,
        )
        return parse_rcon_output(resp)

    async def get_status(
        self,
        bot_id: str,
        *,
        timeout: float | None = None,
    ) -> QueqiaoResponse:
        target_bot_id = _validate_bot_id(bot_id, "get_status")
        return await self.call(target_bot_id, "get_status", None, timeout=timeout)

    async def get_player(
        self,
        bot_id: str,
        *,
        uuid: str | None = None,
        nickname: str | None = None,
        timeout: float | None = None,
    ) -> QueqiaoResponse:
        target_bot_id = _validate_bot_id(bot_id, "get_player")
        norm_uuid = _normalize_optional(uuid)
        norm_nickname = _normalize_optional(nickname)
        if norm_uuid is None and norm_nickname is None:
            raise QueqiaoApiError(target_bot_id, "get_player", "uuid 与 nickname 至少要提供一个")

        payload: dict[str, object] = {}
        if norm_uuid is not None:
            payload["uuid"] = norm_uuid
        else:
            payload["nickname"] = norm_nickname
        return await self.call(target_bot_id, "get_player", payload, timeout=timeout)

    async def get_player_list(
        self,
        bot_id: str,
        *,
        timeout: float | None = None,
    ) -> QueqiaoResponse:
        target_bot_id = _validate_bot_id(bot_id, "get_player_list")
        return await self.call(target_bot_id, "get_player_list", None, timeout=timeout)


api = QueqiaoAPI()

__all__ = ["QueqiaoAPI", "QueqiaoApiError", "ServerStatus", "api"]
