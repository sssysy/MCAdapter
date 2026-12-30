# MCAdapter

<p align="center">
  <a href="https://github.com/Genshin-bots/gsuid_core"><img src="ICON.png" height="256" alt="MinecraftQueqiao"></a>
</p>

<h1 align="center">MCAdapter</h1>
<h4 align="center">基于 gsuid_core 的我的世界鹊桥 V2 协议连接适配器</h4>
<p align="center">
  <a href="https://www.python.org/" target="_blank"><img src="https://img.shields.io/badge/Python-3.12+-blue" alt="Python 3.12+"></a>
  <a href="https://github.com/Genshin-bots/gsuid_core" target="_blank"><img src="https://img.shields.io/badge/gsuid_core-0.13.0+-orange" alt="gsuid_core"></a>
  <a href="https://queqiao-docs.pages.dev/" target="_blank"><img src="https://img.shields.io/badge/QueQiao-0.7.1+-yellow" alt="鹊桥QueQiao V2"></a>
</p>
<div align="center">
  <a href="https://docs.sayu-bot.com/" target="_blank">GsCore 文档</a> &nbsp; · &nbsp;
  <a href="https://queqiao-docs.pages.dev/" target="_blank">鹊桥文档</a>
</div>

## 丨安装提醒

> **注意：该插件为 [早柚核心(gsuid_core)](https://github.com/Genshin-bots/gsuid_core) 的适配器插件，具体安装方式可参考上方 GsCore 插件安装文档**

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

---

## 丨指令列表

<details>
<summary>点击展开</summary>

| 指令 | 简介 |
| :--- | :--- |
| `mcqq状态` | 查看配置/启用/已连接服务器数量与当前挂载的反向 WS 路径 |
| `mcqq列表` | 列出所有已配置服务器（含 `cicode` 开关；`token` 仅显示「已设置 / 未设置」） |
| `mcqq添加 <bot_id> <reverse\|forward> <server_name> [ws_url] [token]` | 新增服务器并立即热生效（可用 `-` 留空可选参数） |
| `mcqq修改 <bot_id> <字段> <值>` | 修改 `server_name` / `mode` / `ws_url` / `access_token` / `enabled`（`true`/`false`）并热生效（`-` 清除可选字段） |
| `mcqq启用 <bot_id>` | 启用指定服务器并热生效 |
| `mcqq禁用 <bot_id>` | 禁用指定服务器并热生效 |
| `mcqq删除 <bot_id>` | 删除指定服务器并热生效 |
| `mcqq重载` | 重新载入所有链接 |

</details>

---


## 丨常见问题

#### 1. 死亡 / 部分玩家事件是英文显示
> 请在鹊桥服务端配置文件 `config.yml` 中开启 `enable_translation` 并按照官方教程放入翻译文件。

#### 2. 群聊消息转发到游戏中有 `[鹊桥]` 等前缀
> 请在鹊桥服务端配置文件 `config.yml` 中修改 `message_prefix` 配置。

#### 3. 修改 `ws_path` 后未生效
> 反向 WS 路由在 GsCore 导入插件时挂载，修改 `ws_path` 后需重启 GsCore 才会生效；其余服务器增删改与启停均支持热生效。

## 丨其他

- 本项目仅供学习使用，请勿用于商业用途
- [GPL-3.0 License](https://github.com/sssysy/MCAdapter)
- [QueQiao Wiki](https://queqiao-docs.pages.dev/)

## 致谢

- [Wuyi 无疑](https://github.com/KimigaiiWuyi)
- [gsuid_core](https://github.com/Genshin-bots/gsuid_core)
- [鹊桥 QueQiao](https://www.mcmod.cn/class/18274.html)
