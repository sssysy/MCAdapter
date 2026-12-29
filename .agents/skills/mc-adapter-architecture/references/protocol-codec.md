# 鹊桥 V2 协议编解码契约

> 核对基准：`docs/QueQiao/`（含 `_core-0.7.1-sources/`，`QueQiao 0.6.1-beta.1` / `core 0.7.1`）与 `docs/queqiao-docs/`。

## 1. 分层边界与公开函数签名

- `protocol/models.py`：定义 V2 `QueqiaoResponse`、`QueqiaoRequest`、`MessageInput`、`PlayerModel`、`TranslateModel`、`AchievementModel`、`ServerStatus`、`EventMetaInfo`、`McVersion`（`tuple[int, int, int]`）、`OutboundAction`（纯 `TypedDict` / `@dataclass`，零 `Any`）。
- `protocol/codec.py`：纯函数，零 `fastapi` / `websockets` / `aiofiles` / `gsuid_core.server` 依赖，仅在 JSON 入口捕获 `json.JSONDecodeError` / `ValueError`：
  - `parse_mc_version(server_type: str, server_version: str, ping_version_name: str | None = None) -> tuple[int, int, int] | None`
  - `normalize_message(message: MessageInput, *, mc_version: tuple[int, int, int] | None = None) -> object`
  - `decode_frame(raw_text: str) -> QueqiaoResponse | dict[str, object] | None`
  - `parse_event_meta(event: dict[str, object]) -> EventMetaInfo | None`
  - `extract_ping_version(response_data: object) -> str | None`
  - `decode_event(event: dict[str, object], *, bot_id: str, bot_self_id: str) -> MessageReceive | None`
  - `encode_send(send: MessageSend, *, chat_image_cicode: bool = False, mc_version: tuple[int, int, int] | None = None) -> OutboundAction | None`
  - `build_request_json(action: str, data: Mapping[str, object] | None, echo: str | None) -> str`
  - `is_response_failed(resp: QueqiaoResponse) -> bool`
  - `is_private_msg_player_not_found(resp: QueqiaoResponse) -> bool`
  - `parse_rcon_output(resp: QueqiaoResponse) -> str`

## 2. 线协议封包格式

- **请求包**：`{"api": "<name>", "data": {...}, "echo": "<optional>"}`（**字段名为 `data`，非 `params`**；`get_status` / `get_player_list` 可省略 `data`）。
- **响应包**：`{"code": 200|400|404, "api": "<name>", "post_type": "response", "status": "SUCCESS"|"FAILED", "message": "...", "data": <optional>, "echo": "<if sent>"}`。
- `TitlePayload` 字段为 **`fade_in` / `stay` / `fade_out`**（ticks，`0..72000`，默认 `20`/`70`/`20`）；`e2e.js` 中 `fadein`/`fadeout` 为上游测试脚本笔误。

## 3. 入站事件映射（鹊桥 V2 → `MessageReceive`）

统一顶层字段（避免 `direct` 误触发 AI 或 `group_id=None` 撞会话）：

- `bot_id = bot_id`（用户自设唯一键，不含 `:`）
- `bot_self_id = config.bot_self_id`（默认 `"bot"`，供 GsCore 判定 `is_tome`）
- `user_type = "group"`
- `group_id = bot_id`
- `user_id = player.nickname`
- `user_pm = 6`（禁填 `0`，避免越权）
- `sender = {"user_id": nickname, "nickname": nickname, "uuid": uuid or "", "avatar": ""}`

| 鹊桥 V2 `sub_type` | `MessageReceive.content` | 说明 |
| --- | --- | --- |
| `player_chat` | `[Message("text", ...), Message("at", ...)]` | 走 GsCore 标准消息流；`@([^\s]+)` 解析为 `at` 段并保留分隔空白 |
| `player_join` | `[Message("meta-mc_player_join", data)]` | 走 `on_meta` 通道，独立于 AI/历史/记忆管道 |
| `player_quit` | `[Message("meta-mc_player_quit", data)]` | 同上 |
| `player_death` | `[Message("meta-mc_player_death", data)]` | 同上；仅读 V2 `TranslateModel`（`death: {key, args, text}`），丢弃旧 `DeathModel` |
| `player_achievement` | `[Message("meta-mc_player_achievement", data)]` | 同上；**实发字段为 `achievement.translation`**（非文档误写的 `translate`），丢弃旧 `achievement.text` |
| `player_command` | `[Message("meta-mc_player_command", data)]` | 同上 |

**关键约束**：

- **禁止**把 `player_join` / `player_quit` 映射到标准 `user_join_group` / `user_exit_group`。
- `PlayerModel` 各平台存在字段缺失（Vanilla 仅 `nickname`、Velocity 仅 `nickname/uuid/is_op`、Paper/Spigot 缺 `max_health` 等），所有可选字段类型均须为 `| None = None`。
- `meta-mc_*` 的 `data` 保留结构化原始 V2 字段，不做订阅过滤、假人过滤和文案格式化。
- 禁止为 V1 短名（如 `chat` / `join`）写别名兼容分支。

## 4. 出站消息映射（`MessageSend` → 鹊桥 V2 请求）

处理顺序（传输层 + 编码层配合）：

1. **拦截 `log_*` 日志包**：仅按级别写 `[MCAdapter]` 日志，禁止发进 MC 服务器。
2. **拦截控制包**：单段 `excute_delete_message` / `excute_ban_user`（保留 Core 拼写 `excute_`）记警告日志 `[MCAdapter]` 并跳过。
3. **即时 `echo` 回执**：若 `send.echo` 非空，立即通过 `bot.resolve_recall` 回注 `MessageReceive(..., content=[Message("recall_message_id", {"echo": send.echo, "id": None})])`，避免 Core `wait_recall` 阻塞 10s。
4. **丢弃无目标帧**：非日志、非控制且 `target_type is None` 时记 debug 日志并丢弃。
5. **目标路由**：`target_type == "direct"` → `send_private_msg`（`nickname = target_id`）；其他目标 → `broadcast`。
6. **图片转换**：
   - 仅当 URL 协议为 `http://` 或 `https://` 时保留链接。
   - `chat_image_cicode = True` → `[[CICode,url=<url>,name=图片]]`。
   - `chat_image_cicode = False`（默认）→ `[图片]`（`light_purple`）+ `show_text` / `open_url` 可点击组件。

## 5. MC 版本自动探测与组件单一 Schema

- **探测来源**：连接建立后异步非阻塞探测一次 `get_status`，以及后续入站事件中的 `server_type` / `server_version`。
- **平台兼容规则**（`parse_mc_version`）：
  - 跳过 `server_type == "origin"`（`server_version` 为 `"unknown"`）和 `server_type == "velocity"`（代理版本号，非 MC 版本）。
  - Paper / Spigot / Folia（Folia 的 `server_type` 为 `"spigot"`）优先提取 `(MC: x.y.z)`。
  - 若 `server_version` 不可解析且 `server_list_ping.reason == "ok"`，回退读取 `server_list_ping.version.name`。
- **单一 Schema 输出（禁止双写）**：
  - `version >= (1, 21, 5)` → snake_case：`click_event`（`url` / `command` / `value`）、`hover_event`（`value`）。
  - 其他 / 未知版本 → camelCase：`clickEvent`（`value`）、`hoverEvent`（`contents`）。
- 服务端仅在 `broadcast` / `send_private_msg` 自动拼接 `message_prefix`，`send_title` / `send_actionbar` 不拼前缀。
