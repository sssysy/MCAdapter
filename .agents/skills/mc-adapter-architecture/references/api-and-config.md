# `QueqiaoAPI`、JSON 配置与运维命令契约

## 1. 对外接口门面（`api.py`）

对外聚合为单一 `QueqiaoAPI` 类并提供模块级单例 `api`，以及统一异常 `QueqiaoApiError`（定义于 `transport/session.py` 并由 `api.py` 导出，保持单向导入）：

- **异常契约**：连接不存在、已断开、参数非法、超时或鹊桥返回错误时，**统一抛出** `QueqiaoApiError`，携带 `bot_id`、`action`、`reason`、`code` 与可选 `response`（脱敏，禁泄露 Token/凭据）。
- **错误判定**：响应包满足 `code != 200 or status == "FAILED"` 即视为失败；**特例**：`send_private_msg` 在目标玩家离线时鹊桥返回 `code == 200, status == "SUCCESS"` 且 `data.target_player is None`（`data.message == "Target player not found."`），`QueqiaoAPI.send_private_msg` **必须**识别并抛出 `QueqiaoApiError`。
- **注意 `404` 复用**：`get_player` 玩家不在线与“接口名未注册”均返回 `404`，通过 `message` 区分。
- **定位参数**：所有定向方法第一个参数统一为 `bot_id: str`，**禁止**兼容猜测 `server_name` 或 `bot_id`。
- **线协议请求字段**：鹊桥 V2 请求 JSON 使用 `"data"`（而非 `"params"`）。

完整方法集合（对应鹊桥 V2 9 个服务端接口：`broadcast`/`send_msg`、`send_title`、`send_actionbar`、`send_private_msg`、`send_rcon_command`、`get_status`、`get_player`、`get_player_list`，服务端另含桩 `send_command`）：

```python
class QueqiaoAPI:
    def is_connected(self, bot_id: str) -> bool: ...
    def list_servers(self) -> list[ServerStatus]: ...

    async def broadcast(
        self, bot_id: str, message: MessageInput, *, timeout: float | None = None
    ) -> QueqiaoResponse: ...

    async def send_title(
        self,
        bot_id: str,
        title: MessageInput | None = None,
        subtitle: MessageInput | None = None,
        *,
        fade_in: int = 20,   # 校验 0 <= v <= 72000（ticks）
        stay: int = 70,      # 校验 0 <= v <= 72000
        fade_out: int = 20,  # 校验 0 <= v <= 72000
        timeout: float | None = None,
    ) -> QueqiaoResponse: ...

    async def send_actionbar(
        self, bot_id: str, message: MessageInput, *, timeout: float | None = None
    ) -> QueqiaoResponse: ...

    async def send_private_msg(
        self,
        bot_id: str,
        message: MessageInput,
        *,
        uuid: str | None = None,      # 与 nickname 至少传一个；uuid 优先
        nickname: str | None = None,
        timeout: float | None = None,
    ) -> QueqiaoResponse: ...

    async def send_rcon_command(
        self, bot_id: str, command: str, *, timeout: float | None = None
    ) -> str: ...  # 拒绝空白或 >1446 UTF-8 字节；直接返回命令输出字符串

    async def get_status(
        self, bot_id: str, *, timeout: float | None = None
    ) -> QueqiaoResponse: ...

    async def get_player(
        self,
        bot_id: str,
        *,
        uuid: str | None = None,      # 至少传一个；uuid 优先；仅查在线玩家
        nickname: str | None = None,
        timeout: float | None = None,
    ) -> QueqiaoResponse: ...

    async def get_player_list(
        self, bot_id: str, *, timeout: float | None = None
    ) -> QueqiaoResponse: ...  # 空列表为 200，非 404

    # 通用逃生舱：鹊桥 V2 新增 API 无需改适配器即可直调（线协议字段为 "data"）
    async def call(
        self,
        bot_id: str,
        action: str,
        data: Mapping[str, object] | None = None,
        *,
        timeout: float | None = None,
    ) -> QueqiaoResponse: ...
```

- 编码 `MessageInput` 时使用对应会话自动探测并缓存的 MC 版本（未连接或尚未探测到时按未知版本处理）。

## 2. 依赖与 WebConsole 原生配置（`StringConfig` → `data/MCAdapter/config.json`）

- `pyproject.toml` 声明：`requires-python = ">=3.12"`，`dependencies = ["websockets>=13.1", "aiofiles>=23.0.0"]`，`[tool.pdm] distribution = false`，`[tool.gsuid]` 声明 `kind = "meta"`、`provides = "MCAdapter"`。
- 配置页直接使用 GsCore 原生 `StringConfig` + 两个独立 `GsRepeatGroupConfig`（`reverse_servers` 反向与 `forward_servers` 正向，支持页面增删条目）+ `GsButtonConfig`（`endpoint="/api/mcadapter/apply"`，`register_config_button`），不再使用聊天命令增删改服务器。
- `config_store` 在内存中缓存只读 `AdapterConfig` 快照供同步读取（零数据库表）；`last_errors` 记录校验跳过的异常条目并在应用按钮结果与 `mcqq重载` 中反馈。
- **已移除 `trusted_ips`**：反向 WS 鉴权表仅按服务器条目 `access_token` 校验（空 Token 放行）。

### 全局字段（`CONFIG_DEFAULT` / `AdapterConfig`）

- `default_timeout: float`（默认 `8.0`：API `echo` 等待超时秒数）
- `ws_path: str`（默认 `"/minecraft/ws"`：反向 WS 精确路径，不含 `{server_name}` 占位符）
- `bot_self_id: str`（默认 `"bot"`：写入入站事件 `ev.bot_self_id`，用于识别 `@机器人`；留空或含空白时回退 `"bot"`）
- `reconnect_interval: float`（默认 `5.0`：正向 WS 退避基准秒数）
- `reconnect_max_times: int`（默认 `0`：`0` 表示无限重连）
- `reverse_servers: GsRepeatGroupConfig`（反向 WS 服务器列表：MC 主动连 Core，不含 `mode`/`ws_url`）
- `forward_servers: GsRepeatGroupConfig`（正向 WS 服务器列表：Core 主动连 MC，必填 `ws_url`，不含 `mode`）
- `apply_config: GsButtonConfig`（保存配置后点击，热应用并校验连接；两组跨组校验 `bot_id` 唯一性）

### 服务器条目（`ServerConfig`）

- `bot_id: str`（跨组全局唯一、非空且**禁止包含 `:`**）
- `mode: Literal["forward", "reverse"]`（由所在配置组自动赋予）
- `server_name: str`（非空；反向 WS 匹配 `x-self-name`）
- `ws_url: str`（仅 `forward` 模式必填，须为 `ws://` 或 `wss://` 且 host 非空）
- `access_token: str`（`secret=True` 前端自动脱敏；命令输出与日志**严禁回显原值**，仅展示 `已设置` / `未设置`）
- `chat_image_cicode: bool`（默认 `False`：`True` 时该服出站 HTTP(S) 图片转 `[[CICode,url=<url>,name=图片]]`，`False` 时转 `[图片]` 可点击组件）
- `enabled: bool`

## 3. 配置热生效契约

在 WebConsole 插件配置页保存后点击「应用并重载连接」（或执行 `mcqq重载`）时：

1. 校验字段合法性（`bot_id` 唯一性/非空/无 `:`、`mode` 必填项、`ws_url` 协议与 host、`server_name` 非空），跳过异常条目并记录 `last_errors`；
2. 刷新 `config_store` 内存快照；
3. 立即调用 `await session_manager.apply_config(cfg)`：
   - 停止被删除、被禁用、改为 `reverse` 或连接参数变更的正向客户端任务；
   - 启动新增、启用或参数变更的正向客户端任务；
   - 刷新反向 WS 鉴权查表（旧反向会话被禁用/删除/改 Token/改 `server_name` 时主动关闭旧连接）。
4. 若 `ws_path` 与启动挂载路径不一致，按钮结果或命令回复中明确提示需重启 GsCore 才生效。

## 4. 运维命令契约（`commands.py`）

- 入口声明：`Plugins(name="MCAdapter", force_prefix=["mcqq"], allow_empty_prefix=False)`。
- 服务与权限：`SV("MCAdapter管理", pm=0, priority=5)`（仅超级管理员/主人）。
- 服务器增删改启停已全部迁移至 WebConsole 原生插件配置页，命令仅保留排障与重载（全部脱敏）：
  - `状态`：在线会话数、已连接数、反向 `ws_path`
  - `列表`：列出所有已配置服务器（`bot_id`、`mode`、`server_name`、`enabled`、`connected`、`cicode`、探测到的 `mc_version`、`token=已设置/未设置`）
  - `重载`：重新读取磁盘 `config.json` 并热应用
