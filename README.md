# MCAdapter

<h1 align="center">MCAdapter</h1>
<h4 align="center">基于 gsuid_core 的我的世界鹊桥（QueQiao V2）连接适配器与元插件</h4>
<p align="center">
  <a href="https://www.python.org/" target="_blank"><img src="https://img.shields.io/badge/Python-3.12+-blue" alt="Python 3.12+"></a>
  <a href="https://github.com/Genshin-bots/gsuid_core" target="_blank"><img src="https://img.shields.io/badge/gsuid_core-latest-orange" alt="gsuid_core"></a>
  <a href="https://queqiao-docs.pages.dev/" target="_blank"><img src="https://img.shields.io/badge/鹊桥QueQiao-V2%20(core%200.7.1+)-yellow" alt="鹊桥QueQiao V2"></a>
  <a href="https://github.com/sssysy/MCAdapter" target="_blank"><img src="https://img.shields.io/badge/kind-meta-brightgreen" alt="GsCore Meta Plugin"></a>
</p>
<div align="center">
  <a href="https://docs.sayu-bot.com/" target="_blank">GsCore 文档</a> &nbsp; · &nbsp;
  <a href="https://queqiao-docs.pages.dev/" target="_blank">鹊桥文档</a> &nbsp; · &nbsp;
  <a href="https://github.com/sssysy/MinecraftQueqiao" target="_blank">MinecraftQueqiao</a>
</div>

## 丨安装提醒

> **注意：本插件为 [早柚核心（gsuid_core）](https://github.com/Genshin-bots/gsuid_core) 的元插件（`kind = "meta"`、`provides = "MCAdapter"`）与鹊桥 V2 协议适配器。**
>
> **本插件仅负责正向/反向 WebSocket 连接、协议与 GsCore 消息段双向翻译，以及对外暴露 `QueqiaoAPI`；群服转发、RCON 管理、传送等业务功能请配合 [MinecraftQueqiao](https://github.com/sssysy/MinecraftQueqiao) 或自行调用元插件 API 使用。**

## 丨安装与接入教程

#### 1. 安装鹊桥服务端
<details>
<summary>点击展开</summary>

前往 [Modrinth](https://modrinth.com/plugin/queqiao) 或 [CurseForge](https://www.curseforge.com/minecraft/mc-mods/queqiao) 下载并安装服务端对应的 `插件 / Mod`。
- 插件端配置文件位于 `./plugins/QueQiao/config.yml`。
- 模组端配置文件位于 `./config/QueQiao/config.yml`。

</details>

#### 2. 配置鹊桥 `config.yml`（二选一）
<details>
<summary>点击展开：反向 WebSocket 连接（推荐，MC 主动连 GsCore）</summary>

```yaml
server_name: "MyServer"        # 服务器名称（须与 MCAdapter 中配置的 server_name 一致）
access_token: "your_token"     # 可留空；留空时 MCAdapter 不校验 Token

websocket_server:
  enable: false                # 关闭

websocket_client:
  enable: true                 # 开启
  reconnect_interval: 5
  reconnect_max_times: 0
  url_list:
    - "ws://127.0.0.1:8765/minecraft/ws"
    # 默认精确路径为 /minecraft/ws（不含服务器名后缀）
    # 127.0.0.1:8765 应为 GsCore 可达地址
```

</details>

<details>
<summary>点击展开：正向 WebSocket 连接（GsCore 主动连 MC）</summary>

```yaml
server_name: "MyServer"        # 服务器名称（须与 MCAdapter 中配置的 server_name 一致）
access_token: "your_token"     # 可留空；仅非空时 MCAdapter 发送 Bearer Token

websocket_server:
  enable: true                 # 开启
  host: "0.0.0.0"              # 需确保 GsCore 可达
  port: 8080

websocket_client:
  enable: false                # 关闭
```

</details>

#### 3. 启动 Minecraft 服务器

#### 4. 在 GsCore 中安装本插件
- **方法一（推荐）**：直接对 bot 发送 `core安装插件MCAdapter`，然后重启 Core
- **方法二**：手动安装，在 `gsuid_core/plugins/` 目录下执行：

  ```bash
  git clone https://github.com/sssysy/MCAdapter.git
  ```

依赖项（`websockets>=13.1`、`aiofiles>=23.0.0`）会在 GsCore 启动时自动安装。

#### 5. 添加服务器（热生效，无需重启）
<details>
<summary>点击展开</summary>

使用主人权限（`pm=0`）发送指令添加服务器：

- **反向连接（`reverse`）**：
  ```text
  mcqq添加 my_mc reverse MyServer - your_token
  ```
- **正向连接（`forward`）**：
  ```text
  mcqq添加 my_mc forward MyServer ws://127.0.0.1:8080 your_token
  ```
- 完整语法：`mcqq添加 <bot_id> <reverse|forward> <server_name> [ws_url] [token]`
  - `<bot_id>`：用户自定义全局唯一标识，**不能包含冒号 `:` 或空白字符**；
  - `<server_name>`：须与鹊桥 `config.yml` 中的 `server_name` 一致；
  - 可选参数可用 `-` 表示留空或清除。
- 也可直接编辑 `data/MCAdapter/config.json`，然后发送 `mcqq重载` 使其热生效。

</details>

#### 6. 刷新服务器端鹊桥插件
- 在 Minecraft 服务器控制台输入 `queqiao reload` 以重载服务端鹊桥。

#### 7. 配置文件说明（`data/MCAdapter/config.json`）
<details>
<summary>点击展开</summary>

| 配置项 | 默认值 | 说明 |
| :--- | :--- | :--- |
| **`default_timeout`** | `8.0` | API 请求等待 `echo` 响应的默认超时时间（秒） |
| **`ws_path`** | `"/minecraft/ws"` | 反向 WebSocket 精确路径（修改后需重启 GsCore 生效） |
| **`bot_self_id`** | `"bot"` | 写入入站事件 `ev.bot_self_id`，用于识别 `@机器人`（留空或含空白时回退为 `"bot"`） |
| **`reconnect_interval`** | `5.0` | 正向 WebSocket 指数退避重连基准间隔（秒，区间 `[1, 60]`） |
| **`reconnect_max_times`** | `0` | 正向 WebSocket 最大重连次数（`0` 表示无限重连） |
| **`servers`** | `[]` | 服务器列表，每项含 `bot_id`、`mode`、`server_name`、`ws_url`、`access_token`、`chat_image_cicode`（开启后该服出站 HTTP(S) 图片转为 `[[CICode,url=<url>,name=图片]]`，需安装 [ChatImage](https://www.mcmod.cn/class/9111.html) Mod；关闭时发送可点击 `[图片]` 占位）、`enabled` |

> 安全说明：`access_token` 为敏感字段，在所有命令输出与日志中均脱敏为「已设置 / 未设置」，不会回显原值。反向 WS 鉴权严格校验 `Authorization: Bearer <access_token>`；`access_token` 为空时直接放行。

</details>

---

## 丨指令列表

<details>
<summary>点击展开（均需 <code>mcqq</code> 前缀，仅主人 <code>pm=0</code> 可用）</summary>

| 指令 | 简介 |
| :--- | :--- |
| `mcqq状态` | 查看配置/启用/已连接服务器数量与当前挂载的反向 WS 路径 |
| `mcqq列表` | 列出所有已配置服务器（含 `cicode` 开关；`token` 仅显示「已设置 / 未设置」） |
| `mcqq添加 <bot_id> <reverse\|forward> <server_name> [ws_url] [token]` | 新增服务器并立即热生效（可用 `-` 留空可选参数） |
| `mcqq修改 <bot_id> <字段> <值>` | 修改 `server_name` / `mode` / `ws_url` / `access_token` / `enabled`（`true`/`false`）并热生效（`-` 清除可选字段） |
| `mcqq启用 <bot_id>` | 启用指定服务器并热生效 |
| `mcqq禁用 <bot_id>` | 禁用指定服务器并热生效 |
| `mcqq删除 <bot_id>` | 删除指定服务器并热生效 |
| `mcqq重载` | 重新读取 `data/MCAdapter/config.json` 并热生效（若修改了 `ws_path` 会提示需重启） |

</details>

---

## 丨元插件 API 与事件约定（给其他插件开发者）

<details>
<summary>点击展开</summary>

### 调用 `QueqiaoAPI`

`MCAdapter` 声明了 `kind = "meta"`、`provides = "MCAdapter"`，软依赖插件无需 `try/except`，先判空再导入：

```python
from gsuid_core.meta_plugins import import_api

if import_api("MCAdapter") is None:
    return  # 未安装 MCAdapter，优雅降级
from MCAdapter.api import QueqiaoApiError, api

try:
    await api.broadcast("my_mc", "你好，服务器！")
    output = await api.send_rcon_command("my_mc", "list")
except QueqiaoApiError as exc:
    print(exc.bot_id, exc.action, exc.reason)
```

所有定向方法均以 `bot_id` 为唯一标识，常用方法：
- `is_connected(bot_id)` / `list_servers()`
- `broadcast(bot_id, message, *, timeout=None)`
- `send_title(bot_id, title=None, subtitle=None, *, fade_in=20, stay=70, fade_out=20, timeout=None)`
- `send_actionbar(bot_id, message, *, timeout=None)`
- `send_private_msg(bot_id, message, *, uuid=None, nickname=None, timeout=None)`（`uuid` 优先；玩家离线时统一抛 `QueqiaoApiError`）
- `send_rcon_command(bot_id, command, *, timeout=None)`（返回输出文本，限制 1446 UTF-8 字节）
- `get_status(bot_id, *, timeout=None)` / `get_player(bot_id, *, uuid=None, nickname=None, timeout=None)` / `get_player_list(bot_id, *, timeout=None)`
- `call(bot_id, action, data=None, *, timeout=None)`（通用 V2 接口透传）

### 入站事件映射

- `player_chat` → 标准 `text` / `at` 消息段（`@xxx` 按空白符或消息末尾截止解析为 `at` 段并保留分隔空白；`user_type="group"`、`group_id=bot_id`、`user_id=玩家昵称`、`bot_self_id=配置的 bot_self_id`）
- 非聊天事件 → GsCore `on_meta` 通道（避免与 QQ 群进退群冲突）：
  - `mc_player_join` / `mc_player_quit` / `mc_player_death` / `mc_player_achievement`（使用 `achievement.translation`） / `mc_player_command`

</details>

---

## 丨常见问题

#### 1. 死亡 / 部分玩家事件是英文显示
> 请在鹊桥服务端配置文件 `config.yml` 中开启 `enable_translation` 并按照官方教程放入翻译文件。

#### 2. 群聊消息转发到游戏中有 `[鹊桥]` 等前缀
> 请在鹊桥服务端配置文件 `config.yml` 中修改 `message_prefix` 配置。

#### 3. 支持正向 WebSocket 连接吗？
> 支持。添加服务器时将 `mode` 设为 `forward` 并填入 `ws://` 或 `wss://` 地址即可；`MCAdapter` 会自动发送 `x-self-name`、`x-client-origin: gscore` 以及（非空时）`Authorization: Bearer <token>`，并按指数退避自动重连。

#### 4. 修改 `ws_path` 后未生效
> 反向 WS 路由在 GsCore 导入插件时挂载，修改 `ws_path` 后需重启 GsCore 才会生效；其余服务器增删改与启停均支持热生效。

#### 5. 点击 / 悬停组件如何适配不同 MC 版本？
> `MCAdapter` 会在建连后异步探测 `get_status` 并随入站事件刷新 MC 版本（跳过 `vanilla` 的 `unknown` 与 `velocity` 代理版本，必要时回退 `server_list_ping.version.name`），`< 1.21.5` 输出 `clickEvent`/`hoverEvent`，`>= 1.21.5` 输出 `click_event`/`hover_event`。

## 丨其他

- 本项目仅供学习使用，请勿用于商业用途
- [GPL-3.0 License](https://github.com/sssysy/MCAdapter)
- [QueQiao Wiki](https://queqiao-docs.pages.dev/)

## 致谢

- [Wuyi 无疑](https://github.com/KimigaiiWuyi)
- [gsuid_core](https://github.com/Genshin-bots/gsuid_core)
- [鹊桥 QueQiao](https://www.mcmod.cn/class/18274.html)
