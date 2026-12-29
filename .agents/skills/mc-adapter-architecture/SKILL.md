---
name: mc-adapter-architecture
description: >
  当用户要求开发、维护、排查或重构 MCAdapter 插件的协议编解码、正向/反向 WebSocket 连接、
  ServerSession 会话路由、QueqiaoAPI 门面、JSON 配置热生效、鉴权或运维命令时触发。
  通用代码红线、工作流纪律和导入约束遵循根目录 AGENTS.md。
---

# MCAdapter 核心架构与设计契约

> 本 Skill 记录 MCAdapter 已拍板的架构边界与设计契约，按需查阅 `references/`，不要一次性全量加载。

## 快速导航

| 专题 | 文档 |
| --- | --- |
| 鹊桥 V2 协议模型、`player_chat` 与 `meta-mc_*` 事件映射、下行编码 | [references/protocol-codec.md](references/protocol-codec.md) |
| 正向/反向双模式驱动、`ServerSession`、`bot_id` 路由与新连接顶旧连接 | [references/transport-session.md](references/transport-session.md) |
| `QueqiaoAPI` 类、`QueqiaoApiError`、JSON 配置结构与热生效契约 | [references/api-and-config.md](references/api-and-config.md) |

## 主链路总览

```text
鹊桥 V2 (reverse server / forward client)
  └─ transport/{reverse.py, forward.py}
       └─ transport/session.py (ServerSession，按 bot_id 1:1 映射 GsCore _Bot)
            ├─ 响应帧（带 echo） -> 唤醒对应 pending Future
            └─ 事件帧 -> protocol/codec.py decode_event() -> MessageReceive
                 ├─ player_chat -> 标准 text 消息段（普通消息流）
                 └─ 非聊天事件  -> Message("meta-mc_<event>", data)（on_meta 通道）

GsCore 插件
  ├─ 标准发消息 -> MessageSend -> ServerSession -> codec.encode_send() -> broadcast / send_private_msg
  └─ 专有 API   -> api.py QueqiaoAPI.xxx(bot_id, ...) / api.call(bot_id, action, params)
```

## 关键架构红线

- **元插件门面（方案 B）**：`pyproject.toml` 声明 `[tool.gsuid]` 的 `kind = "meta"`、`provides = "MCAdapter"`，且 `__init__.py` 显式导入 `from . import api as api` 供 Core 挂载 `MCAdapter.api` 短别名。上游软依赖方（如 `MinecraftQueqiao`）直接通过 `gsuid_core.meta_plugins.import_api("MCAdapter")` 判空后导入 `from MCAdapter.api import ...`（无需 `try/except` 或 `Protocol` 桥接）。
- **零业务耦合**：不建业务数据库表、不存业务元数据（群服绑定/外显名/玩家绑定/假人过滤/订阅过滤/游戏内指令分发/V2 文本格式化），也不反向读取 `MinecraftQueqiao` 的库或配置。
- **`bot_id` 是唯一路由主键**：由用户绑定服务器时自设，全局唯一、非空且**禁止包含 `:`**；`server_name`（`x-self-name`）仅用于反向握手匹配配置找出 `bot_id`；`ev.bot_self_id` 写入全局配置的 `bot_self_id`（默认 `"bot"`），供 GsCore 判定 `@机器人`（`is_tome=True`）。`QueqiaoAPI` 禁止做 `bot_id` 与 `server_name` 双兼容自动猜测。
- **协议层纯函数化**：`protocol/{models,codec}.py` 不得依赖 `fastapi`、`websockets`、`aiofiles` 或 `gsuid_core.server`；所有 V2 消息解析必须通过明确类型（`TypedDict` / `@dataclass` / `msgspec.Struct`）收窄，仅在 JSON 入口捕获 `json.JSONDecodeError` / `ValueError`。
- **新连接顶掉旧连接**：同一 `bot_id` 重复接入时，先显式关闭旧底层 WS 连接，再替换 `SessionManager` 中的会话并接入 GsCore。
- **配置热生效**：异步 JSON 配置（`aiofiles` 原子写）增删改查后立即生效（热启停正向客户端 + 实时刷新反向鉴权表），无需重启 GsCore；若修改 `ws_path`，须重启 GsCore 才重挂路由。
- **仅认鹊桥 V2**：不写 V1 `sub_type` 别名或旧协议兼容分支；死亡/成就只按 `0.4.1+`/`0.6.0+` `TranslateModel` 读取（`PlayerAchievementEvent` 为 **`translation`**），不回退 `DeathModel`/`achievement.text`。
- **仅文本帧 + 原生 Ping/Pong**：忽略二进制帧，不做 JSON 心跳；两端均采用 60s 原生 WS Ping/Pong。
- **参考资料**：上游源码与 `io.github.17theword.queqiao:core:0.7.1` 源码保存在 `docs/QueQiao/`（含 `_core-0.7.1-sources/`），文档镜像在 `docs/queqiao-docs/`。
