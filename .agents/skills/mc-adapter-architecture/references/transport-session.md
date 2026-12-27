# 传输层与会话生命周期契约

## 1. 会话模型（1 台服 = 1 个 `ServerSession` = 1 个 GsCore `_Bot`）

- `transport/session.py` 维护 `QueqiaoApiError`、`ServerSession` 与 `SessionManager`（唯一索引键：`bot_id`，非空且禁止 `:`）。
- 每个 `ServerSession` 内聚：
  - 底层连接发送接口（抽象屏蔽正向/反向差异）；
  - GsCore `CoreSocket`（`gss.connect(socket.websocket, bot_id)` 注册，复用核心 300s 保留窗口）；
  - `bot._process(shutdown_event)` 独立任务（若 300s 后重建为新 `_Bot` 对象，必须检测 `process_bot is not bot` 并重启任务）；
  - 独立 `asyncio.Lock` 串行化 WS 写入；
  - `echo -> asyncio.Future` 请求-响应关联表（断线/关闭时统一取消并抛出 `QueqiaoApiError`）；
  - 缓存的 `McVersion`（连接成功后异步非阻塞发 `get_status` 探测一次，后续事件 `EventMetaInfo` 动态更新；手动 `mc_version` 优先）。
- **无多余事件缓冲队列**：入站事件解析后直接经 `run_inbound_event`（配 `_INBOUND_SLOTS` 信号量）调度，先检查 `bot.resolve_recall(msg)`。
- **帧类型与心跳**：仅处理**文本帧**，忽略二进制帧；**无 JSON 心跳**，正/反向统一使用原生 WS Ping/Pong（`ping_interval=60, ping_timeout=60`）。

## 2. 重复连接策略（新连接顶掉旧连接）

- `gss.connect(ws, bot_id)` 只替换 `active_ws[bot_id]`，不会替适配器关闭旧的底层协议 WS。
- `SessionManager.attach(bot_id, new_session)` 必须显式执行：若同 `bot_id` 已有旧连接且不是同一对象，先取消旧 pending 请求并关闭旧底层 WS，再登记新连接并调用 `gss.connect`。
- 断开清理 `finally` 必须校验当前登记对象 `is session`，避免旧连接晚到误删新连接。

## 3. 反向 WS 驱动（`transport/reverse.py`）

- 在插件导入期挂载精确 FastAPI 路由 `ws_path`（默认 `"/minecraft/ws"`，**不挂载** `/minecraft/ws/{server_name}`）。
- 握手鉴权流程（拒绝时统一关闭码 **`1008`** 并记 `[MCAdapter]` 警告日志，**禁打印 Token 原值**）：
  1. 仅从请求头读取 `x-self-name`（大小写不敏感，无 query/path 回退），必填并经 `urllib.parse.unquote_plus` 解码；
  2. 检查可选 `x-client-origin`：仅拒绝回环自连（`origin.lower() == "gscore"`）；
  3. 在当前 `config_store.get()` 的**已启用反向服**中按 `server_name` 查表找出唯一 `bot_id` 与 `access_token`（未登记或未启用拒连）；
  4. 若该条目 `access_token` 非空，仅从 `Authorization` 请求头校验，使用 `hmac.compare_digest` 严格常量时间匹配 `"Bearer " + access_token`（不接受裸 Token 或 `?token=`）；
  5. 若该条目 `access_token` 为空，**直接放行**（已移除 `trusted_ips` 策略）。

## 4. 正向 WS 驱动（`transport/forward.py`）

- `ForwardClientManager` 由 `SessionManager` 统一托管，使用原生异步 `websockets` 连接配置中的 `ws_url`（校验协议为 `ws`/`wss` 且 host 非空）。
- 请求头构造：
  - `x-self-name`: `urllib.parse.quote_plus(server_name)`
  - `x-client-origin`: `"gscore"`
  - `Authorization`: **仅当 `access_token` 非空时**写入 `"Bearer " + access_token`（空 Token 不发送空 Bearer 头）
- 保活与重连：
  - `ping_interval=60, ping_timeout=60`
  - 指数退避：`min(base * 2^attempt, 60.0)`，钳制在 `[1.0, 60.0]` 秒；默认 `reconnect_interval=5.0`，`reconnect_max_times=0`（`0` 表示无限重连）。
- 响应配置热更新（`sync_servers`）与关闭事件（`stop_all`），立即取消退出，不留孤儿 Task。
- 与反向驱动共用同一个 `SessionManager`，上层 `codec` 与 `api` 不感知连接方向。
