from __future__ import annotations

import re
import json
from uuid import UUID
from urllib.parse import urlsplit
from collections.abc import Mapping

from gsuid_core.logger import logger
from gsuid_core.models import Message, MessageSend, MessageReceive

from .models import (
    McVersion,
    MessageInput,
    EventMetaInfo,
    OutboundAction,
    QueqiaoResponse,
)

_MC_PREFIX_VERSION_RE = re.compile(r"MC:\s*(\d+)\.(\d+)(?:\.(\d+))?")
_SEMVER_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
_AT_MENTION_RE = re.compile(r"@([^\s]+)")
_NOTICE_EVENTS = frozenset({"player_join", "player_quit", "player_death", "player_achievement"})
_MESSAGE_EVENTS = frozenset({"player_chat", "player_command"})
_SNAKE_VERSION_MIN: McVersion = (1, 21, 5)


def _match_version(text: str) -> McVersion | None:
    match = _MC_PREFIX_VERSION_RE.search(text)
    if match is None:
        match = _SEMVER_RE.search(text)
    if match is None:
        return None
    major = int(match.group(1))
    minor = int(match.group(2))
    patch = int(match.group(3)) if match.group(3) is not None else 0
    return (major, minor, patch)


def _is_http_url(value: str) -> bool:
    parsed = urlsplit(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _normalize_uuid(value: str) -> str | None:
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        parsed = UUID(cleaned)
    except ValueError:
        return None
    if parsed.int == 0:
        return None
    return str(parsed)


def _is_translate_model(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    if "text" not in value or not isinstance(value["text"], str):
        return False
    if "key" in value and value["key"] is not None and not isinstance(value["key"], str):
        return False
    if "args" in value and value["args"] is not None:
        args = value["args"]
        if not isinstance(args, list):
            return False
        for item in args:
            if not _is_translate_model(item):
                return False
    return True


def _build_image_component(url: str, *, mc_version: McVersion | None) -> dict[str, object]:
    if mc_version is not None and mc_version >= _SNAKE_VERSION_MIN:
        return {
            "text": "[图片]",
            "color": "light_purple",
            "click_event": {"action": "open_url", "url": url},
            "hover_event": {"action": "show_text", "value": "点击查看图片"},
        }
    return {
        "text": "[图片]",
        "color": "light_purple",
        "clickEvent": {"action": "open_url", "value": url},
        "hoverEvent": {"action": "show_text", "contents": "点击查看图片"},
    }


def _normalize_click_event(raw: object, *, use_snake: bool) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise ValueError("click event 必须是对象")
    if "action" not in raw or not isinstance(raw["action"], str):
        raise ValueError("click event 缺少合法 action 字段")
    action = raw["action"].lower()

    if use_snake:
        result: dict[str, object] = {"action": action}
        if action == "open_url":
            url_val = raw["url"] if "url" in raw else (raw["value"] if "value" in raw else None)
            if not isinstance(url_val, str):
                raise ValueError("open_url 缺少字符串 url/value")
            result["url"] = url_val
        elif action in {"run_command", "suggest_command"}:
            cmd_val = raw["command"] if "command" in raw else (raw["value"] if "value" in raw else None)
            if not isinstance(cmd_val, str):
                raise ValueError(f"{action} 缺少字符串 command/value")
            result["command"] = cmd_val
        elif action == "change_page":
            page_val = raw["page"] if "page" in raw else (raw["value"] if "value" in raw else None)
            if not isinstance(page_val, (int, str)):
                raise ValueError("change_page 缺少 page/value")
            result["page"] = page_val
        else:
            val = raw["value"] if "value" in raw else None
            if val is not None:
                result["value"] = val
        return result

    value: object | None = None
    for key in ("value", "url", "command", "page"):
        if key in raw:
            value = raw[key]
            break
    if value is None:
        raise ValueError("clickEvent 缺少 value 字段")
    return {"action": action, "value": value}


def _normalize_hover_event(raw: object, *, use_snake: bool) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise ValueError("hover event 必须是对象")
    if "action" not in raw or not isinstance(raw["action"], str):
        raise ValueError("hover event 缺少合法 action 字段")
    action = raw["action"].lower()

    if action == "show_text":
        payload = raw["value"] if "value" in raw else (raw["contents"] if "contents" in raw else None)
        if payload is None:
            raise ValueError("show_text 缺少 value/contents")
        if use_snake:
            return {"action": action, "value": payload}
        return {"action": action, "contents": payload}

    copied: dict[str, object] = {}
    for key, val in raw.items():
        if key == "action":
            copied["action"] = action
        else:
            copied[key] = val
    return copied


def _normalize_component_dict(raw: dict[str, object], *, mc_version: McVersion | None) -> dict[str, object]:
    # 拒绝 Adventure 包装结构，避免发入 MC 后触发服务端 500
    if "type" in raw and "data" in raw and "text" not in raw:
        raise ValueError("不支持 Adventure 包装格式，请使用 Minecraft 原生文本组件")

    use_snake = mc_version is not None and mc_version >= _SNAKE_VERSION_MIN
    result: dict[str, object] = {}
    click_raw: object | None = None
    hover_raw: object | None = None

    for key, val in raw.items():
        if key in {"click_event", "clickEvent"}:
            if click_raw is None:
                click_raw = val
        elif key in {"hover_event", "hoverEvent"}:
            if hover_raw is None:
                hover_raw = val
        elif key == "extra":
            if not isinstance(val, list):
                raise ValueError("extra 必须是数组")
            result["extra"] = [_normalize_message_item(item, mc_version=mc_version) for item in val]
        else:
            result[key] = val

    if click_raw is not None:
        click_key = "click_event" if use_snake else "clickEvent"
        result[click_key] = _normalize_click_event(click_raw, use_snake=use_snake)
    if hover_raw is not None:
        hover_key = "hover_event" if use_snake else "hoverEvent"
        result[hover_key] = _normalize_hover_event(hover_raw, use_snake=use_snake)
    return result


def parse_mc_version(
    server_type: str,
    server_version: str,
    ping_version_name: str | None = None,
) -> McVersion | None:
    st = server_type.strip().lower()
    sv = server_version.strip()
    if st not in {"origin", "velocity"} and sv and sv.lower() != "unknown":
        parsed = _match_version(sv)
        if parsed is not None:
            return parsed
    if ping_version_name is not None:
        ping_sv = ping_version_name.strip()
        if ping_sv:
            return _match_version(ping_sv)
    return None


def extract_ping_version(response_data: object) -> str | None:
    if not isinstance(response_data, dict):
        return None
    if "server_list_ping" not in response_data:
        return None
    ping = response_data["server_list_ping"]
    if not isinstance(ping, dict):
        return None
    if "reason" not in ping or ping["reason"] != "ok":
        return None
    if "version" not in ping:
        return None
    version = ping["version"]
    if not isinstance(version, dict) or "name" not in version:
        return None
    name = version["name"]
    if not isinstance(name, str):
        return None
    stripped = name.strip()
    return stripped if stripped else None


def parse_event_meta(event: dict[str, object]) -> EventMetaInfo | None:
    if "server_type" not in event or "server_version" not in event:
        return None
    server_type = event["server_type"]
    server_version = event["server_version"]
    if not isinstance(server_type, str) or not isinstance(server_version, str):
        return None
    st = server_type.strip()
    sv = server_version.strip()
    if not st or not sv:
        return None
    return EventMetaInfo(server_type=st, server_version=sv)


def _normalize_message_item(
    item: object,
    *,
    mc_version: McVersion | None = None,
) -> object:
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        if not all(isinstance(k, str) for k in item):
            raise ValueError("消息组件键必须是字符串")
        typed_dict: dict[str, object] = {k: v for k, v in item.items() if isinstance(k, str)}
        return _normalize_component_dict(typed_dict, mc_version=mc_version)
    if isinstance(item, list):
        return [_normalize_message_item(sub, mc_version=mc_version) for sub in item]
    raise ValueError("消息内容必须是 str、dict 或 list")


def normalize_message(
    message: MessageInput,
    *,
    mc_version: McVersion | None = None,
) -> object:
    return _normalize_message_item(message, mc_version=mc_version)


def decode_frame(raw_text: str) -> QueqiaoResponse | dict[str, object] | None:
    try:
        loaded = json.loads(raw_text)
    except (json.JSONDecodeError, ValueError):
        logger.warning("[MCAdapter] 收到非法 JSON 帧，已忽略")
        return None
    if not isinstance(loaded, dict):
        return None
    if "post_type" not in loaded or not isinstance(loaded["post_type"], str):
        return None
    if loaded["post_type"] != "response":
        return loaded

    if "code" not in loaded or not _is_strict_int(loaded["code"]):
        logger.warning("[MCAdapter] 响应帧缺少合法 code 字段，已忽略")
        return None
    api_val = loaded["api"] if "api" in loaded and isinstance(loaded["api"], str) else None
    status_val = loaded["status"] if "status" in loaded and isinstance(loaded["status"], str) else ""
    message_val = loaded["message"] if "message" in loaded and isinstance(loaded["message"], str) else ""
    data_val: object = loaded["data"] if "data" in loaded else None
    echo_val = loaded["echo"] if "echo" in loaded and isinstance(loaded["echo"], str) else None
    return QueqiaoResponse(
        api=api_val,
        code=int(loaded["code"]),
        post_type="response",
        status=status_val,
        message=message_val,
        data=data_val,
        echo=echo_val,
    )


def _validate_death_event(event: dict[str, object]) -> bool:
    if "death" not in event:
        return False
    return _is_translate_model(event["death"])


def _validate_achievement_event(event: dict[str, object]) -> bool:
    if "achievement" not in event:
        return False
    achievement = event["achievement"]
    if not isinstance(achievement, dict):
        return False
    if "key" not in achievement or not isinstance(achievement["key"], str):
        return False
    # 严格按 V2/core 0.7.1 校验：拒绝旧版 achievement.text 与错误字段名 translate
    if "text" in achievement or "translate" in achievement:
        return False
    if "translation" in achievement and achievement["translation"] is not None:
        if not _is_translate_model(achievement["translation"]):
            return False
    if "display" in achievement and achievement["display"] is not None:
        display = achievement["display"]
        if not isinstance(display, dict):
            return False
        for field in ("title", "description"):
            if field in display and display[field] is not None:
                if not _is_translate_model(display[field]):
                    return False
    return True


def _parse_chat_segments(text: str) -> list[Message]:
    if not text:
        return [Message("text", "")]

    # 保留分隔空白，保证 ev.content 可无损还原原消息；GsCore 会自行 strip ev.raw_text
    segments: list[Message] = []
    cursor = 0
    for match in _AT_MENTION_RE.finditer(text):
        start, end = match.span()
        if start > cursor:
            segments.append(Message("text", text[cursor:start]))
        segments.append(Message("at", match.group(1)))
        cursor = end
    if cursor < len(text):
        segments.append(Message("text", text[cursor:]))
    return segments


def decode_event(
    event: dict[str, object],
    *,
    bot_id: str,
    bot_self_id: str,
) -> MessageReceive | None:
    if "post_type" not in event or "sub_type" not in event or "player" not in event:
        return None
    post_type = event["post_type"]
    sub_type = event["sub_type"]
    player = event["player"]
    if not isinstance(post_type, str) or not isinstance(sub_type, str) or not isinstance(player, dict):
        return None
    if "nickname" not in player or not isinstance(player["nickname"], str) or not player["nickname"]:
        return None

    nickname = player["nickname"]
    raw_uuid = player["uuid"] if "uuid" in player and isinstance(player["uuid"], str) else ""
    norm_uuid = _normalize_uuid(raw_uuid) or ""
    user_id = norm_uuid if norm_uuid else nickname
    msg_id = event["message_id"] if "message_id" in event and isinstance(event["message_id"], str) else ""
    sender: dict[str, object] = {
        "user_id": user_id,
        "nickname": nickname,
        "uuid": norm_uuid,
        "avatar": "",
    }

    if sub_type in _MESSAGE_EVENTS:
        if post_type != "message":
            return None
        if sub_type == "player_chat":
            if "message" not in event or not isinstance(event["message"], str):
                return None
            content = _parse_chat_segments(event["message"])
        else:
            content = [Message(f"meta-mc_{sub_type}", dict(event))]
    elif sub_type in _NOTICE_EVENTS:
        if post_type != "notice":
            return None
        if sub_type == "player_death" and not _validate_death_event(event):
            logger.debug("[MCAdapter] 忽略不符合 V2 Translate 结构的 player_death 事件")
            return None
        if sub_type == "player_achievement" and not _validate_achievement_event(event):
            logger.debug("[MCAdapter] 忽略不符合 V2 结构的 player_achievement 事件")
            return None
        content = [Message(f"meta-mc_{sub_type}", dict(event))]
    else:
        return None

    is_op = "is_op" in player and isinstance(player["is_op"], bool) and player["is_op"]
    user_pm = 2 if is_op else 6
    return MessageReceive(
        bot_id=bot_id,
        bot_self_id=bot_self_id,
        msg_id=msg_id,
        user_type="group",
        group_id=bot_id,
        user_id=user_id,
        sender=sender,
        user_pm=user_pm,
        content=content,
    )


def encode_send(
    send: MessageSend,
    *,
    chat_image_cicode: bool = False,
    mc_version: McVersion | None = None,
) -> OutboundAction | None:
    if send.target_type is None or send.content is None or not send.content:
        return None

    components: list[dict[str, object]] = []
    for seg in send.content:
        seg_type = seg.type
        seg_data = seg.data
        if seg_type == "text":
            if isinstance(seg_data, str) and seg_data:
                components.append({"text": seg_data, "color": "white"})
        elif seg_type == "image":
            raw_url = seg_data.strip() if isinstance(seg_data, str) else ""
            if raw_url.startswith("link://"):
                raw_url = raw_url[len("link://") :].strip()
            if raw_url and _is_http_url(raw_url):
                if chat_image_cicode:
                    components.append({"text": f"[[CICode,url={raw_url},name=图片]]", "color": "white"})
                else:
                    components.append(_build_image_component(raw_url, mc_version=mc_version))
            else:
                components.append({"text": "[图片]", "color": "white"})
        elif seg_type == "at":
            if isinstance(seg_data, str) and seg_data:
                components.append({"text": f"@{seg_data}", "color": "white"})
        else:
            logger.debug(f"[MCAdapter] 跳过不支持的消息段类型: {seg_type}")

    if not components:
        logger.debug("[MCAdapter] 出站消息无有效内容，已跳过")
        return None

    message_obj: dict[str, object] = (
        components[0] if len(components) == 1 else {"text": "", "color": "white", "extra": components}
    )
    if send.target_type == "direct":
        if not send.target_id:
            logger.debug("[MCAdapter] direct 出站消息缺少 target_id，已跳过")
            return None
        target_uuid = _normalize_uuid(send.target_id)
        target_payload: dict[str, object] = (
            {"uuid": target_uuid, "message": message_obj}
            if target_uuid is not None
            else {"nickname": send.target_id, "message": message_obj}
        )
        return OutboundAction(
            api="send_private_msg",
            data=target_payload,
        )
    return OutboundAction(api="broadcast", data={"message": message_obj})


def build_request_json(
    action: str,
    data: Mapping[str, object] | None,
    echo: str | None,
) -> str:
    payload: dict[str, object] = {
        "api": action,
        "data": dict(data) if data is not None else {},
        "echo": echo,
    }
    return json.dumps(payload, ensure_ascii=False)


def is_response_failed(resp: QueqiaoResponse) -> bool:
    return resp.code != 200 or resp.status == "FAILED"


def is_private_msg_player_not_found(resp: QueqiaoResponse) -> bool:
    if resp.code != 200 or not isinstance(resp.data, dict):
        return False
    return "target_player" in resp.data and resp.data["target_player"] is None


def parse_rcon_output(resp: QueqiaoResponse) -> str:
    if isinstance(resp.data, str):
        return resp.data
    if resp.data is None:
        return ""
    return str(resp.data)
