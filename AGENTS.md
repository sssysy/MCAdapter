# MCAdapter - Agent 开发约定

> 编写须以 `gscore-adapter-development`、`gscore-plugin-development` 和 `mc-adapter-architecture` 为主；如果用户需求和 Skills 冲突，应当询问用户处理方式，而不是自行判断。
> 本文件未覆盖、且会影响对外行为或数据格式的问题，同样先向用户确认，不得自行猜测。

## 项目定位与目录速览

MCAdapter 是运行在 GsCore（Python `>=3.11`）上的鹊桥 V2 协议适配器与元插件（`kind = "meta"`，`provides = "MCAdapter"`），负责正向/反向双模式 WebSocket 连接、协议 ↔ GsCore 消息段双向翻译，以及对外暴露统一的 `QueqiaoAPI` 类。零业务数据库表、零业务规则。

```text
MCAdapter/                      # 插件根目录（扁平结构）
├── pyproject.toml / ruff.toml  # 元数据、依赖（websockets/aiofiles）与独立 Ruff 配置
├── AGENTS.md                   # 本文件（常驻红线与总导航）
├── .agents/skills/             # 按需加载的专题开发 Skill
├── docs/QueQiao/               # 上游源码参考（含 _core-0.7.1-sources/）
├── docs/queqiao-docs/          # 上游文档镜像
├── docs/output/                # 临时测试、抓包与调试产物（已 gitignore）
├── __init__.py                 # Plugins(force_prefix=["mcqq"])、路由挂载与启停钩子
├── config.py                   # 异步 JSON 配置（全局项 + 多服列表，支持热生效）
├── protocol/                   # 纯函数层：V2 模型与无状态编解码（零网络/核心耦合）
│   ├── models.py               #   V2 入站事件 / 出站请求 / 响应 / 组件类型
│   └── codec.py                #   V2 event ↔ MessageReceive；MessageSend ↔ V2 API
├── transport/                  # 传输层：会话与正/反向 WS 驱动
│   ├── session.py              #   ServerSession + SessionManager（按 bot_id 索引）
│   ├── reverse.py              #   FastAPI 反向 WS 路由 + Header/Bearer 鉴权
│   └── forward.py              #   websockets 正向 WS 客户端 + 指数退避重连
├── api.py                      # 对外门面：单一 QueqiaoAPI 类 + QueqiaoApiError + 单例 api
├── commands.py                 # 运维命令（pm=0：状态/列表/重载）
├── help_menu/                  # 插件帮助菜单与图标资源
└── mc_status/                  # 插件额外状态统计（register_status）
```

运行期数据统一存放在 `data/MCAdapter/`（如 `config.json`）。

## Skills 导航（按任务按需读取）

专题架构、协议映射与 API 细节不堆砌在本文件中，按任务读取对应 Skill：

| 任务 | Skill |
| --- | --- |
| 本适配器分层架构、正/反双模式、`QueqiaoAPI`、`meta-mc_*` 与配置热生效 | [mc-adapter-architecture](.agents/skills/mc-adapter-architecture/SKILL.md) |
| GsCore 协议适配器通用规范（`CoreSocket`、`bot_id` 语义、消息段、`on_meta`） | [gscore-adapter-development](.agents/skills/gscore-adapter-development/SKILL.md) |
| GsCore 插件基础（入口 / SV / 触发器 / 配置 / 代码红线） | [gscore-plugin-development](.agents/skills/gscore-plugin-development/SKILL.md) |

---

## 一、工作流纪律

1. **先获“开工”再改代码**：所有任务都必须在用户明确说“开工”后才进行对应代码修改；改完后如果用户不满意需要二次修改，同样必须等用户再次明确说“开工”才允许修改。
2. **不扩大改动面**：不顺手重构无关模块，不扩大当前任务的改动面；用户未要求修改的文件、模块、配置和资源不得触碰，确需改动先询问确认。
3. **严格实现指定方案**：用户指定的方案、枚举值和参数代码必须严格实现，不私自增加中文别名、大小写变体或兼容分支。
4. **修 Bug 边界红线**：
   - 只修复已复现的故障及其直接原因，禁止顺手优化 UI、交互、性能、文案、阈值或产品行为；若修复必须触碰这些边界，先停止并向用户确认。
   - 拿到错误日志时，不得只修单点报错；修复后必须构造脱敏离线样本，完整重跑握手鉴权、事件解码、会话路由、API 调用或下发编码的全链路并逐阶段核对输入输出；无法离线复现时必须明确说明验证缺口。
5. **生产数据纯洁性**：测试数据、抓包样本和调试配置不得成为生产默认值。

---

## 二、编码与导入规范

### 2.1 类型与安全红线（同 `gscore-plugin-development §17.1–17.3`）

- 禁止用 `try/except` 兜底掩盖类型或逻辑错误；仅允许在解析不可信外部输入（如鹊桥原始 JSON 帧）、渲染/发送降级边界，以及观测性 `_ai_return_xxx()` 中按需捕获并记录类型化异常。未获用户要求时禁止自行添加 `to_ai` / `ai_return`。
- 禁止 `cast()`、`type: ignore`（抑制自身代码问题）、`getattr(obj, "x", None)` / `dict.get("x", None)` 兜底。
- 禁止 `Any` 以及把 `object`、裸 `dict`、裸 `list` 当作业务数据；结构化数据使用 `TypedDict`、`@dataclass` 或 `msgspec.Struct`，多形态值用联合类型 + `isinstance` 收窄。
- 所有函数、方法和公开属性必须有完整、可追踪的类型注解。

### 2.2 导入与模块依赖

- **`import` 直达具体模块**：不要在 `__init__.py` 用 `__all__` 聚合转发业务函数。
- **插件本体用相对导入**：包内生产代码必须使用相对导入；外部依赖（如 `gsuid_core`、`websockets`、`fastapi`）保持绝对导入。
- **尽量单向导入**：推荐方向为 `config` / `protocol/{models,codec}` -> `transport/{session,reverse,forward}` -> `api` -> `commands` -> `__init__`。不要专门为了单向导入把代码由简变繁；此时允许跨目录或逆向导入，但**必须主动告知用户**。

### 2.3 常量、注释与路径

- **不滥提顶层常量**：不要把仅使用一两次的字面量提到文件顶部；除非会在本文件反复出现很多次，否则直接内联。
- **克制注释**：注释最多两行，每行不超过 88 个字符，只解释原因、边界或坑，不翻译代码。
- **路径对象**：统一使用 `pathlib.Path`，不拼接字符串路径。

### 2.4 异步与阻塞 I/O（同 `gscore-plugin-development §16.7、§17.1–17.2`）

- 所有可能阻塞的 I/O 都必须是异步的，优先使用原生异步库（`websockets`、`aiofiles`、`httpx.AsyncClient`），禁止在事件循环中调用 `requests`、`time.sleep()` 或同步阻塞读写。
- 如果确无原生异步可用、需要使用 `gsuid_core.pool.to_thread` 或 `asyncio.to_thread()`，**必须先告知并询问用户**。

---

## 三、路径、日志与安全红线

- **运行期数据路径**：用户配置与运行期数据只写 `data/MCAdapter/`，严禁写入插件源码目录。
- **调试产物路径**：测试、抓包与调试产物只能写入 `docs/output/`，不得写到插件根目录或正式数据目录。
- **日志规范**：统一使用 `from gsuid_core.logger import logger`，禁止使用 `print`；前缀固定为 **`[MCAdapter]`**（不加功能名后缀）。严禁输出真实 Token、密码、签名、敏感 URL 查询参数、完整原始响应或大段 Base64。
- **安全边界**：
  - 校验正向 `ws_url` 的协议（`ws` / `wss`）与 host，以及 `bot_id` 非空且不含 `:`。
  - 反向 WS 严格校验 `x-self-name`、`x-client-origin`（仅拒 `"gscore"` 回环）及非空 `access_token` 时的 `Bearer <token>`（常量时间比较）；空 Token 放行（无 `trusted_ips`）。
  - 面向用户的错误只返回简短原因，不暴露堆栈、内部路径、请求头或敏感参数。
  - 源码与配置模板严禁写入真实凭据；`access_token` 等敏感字段在命令输出与日志中不得回显原值。

---

## 四、交付检查

验证必须离线、无真实 MC 服务器且不依赖公网。交付前在插件根目录运行并确认全绿：

```powershell
python -m ruff check .
python -m ruff format --check .
```

修改 JSON 配置模板或 manifest 后同步校验 JSON 合法性；涉及协议编解码、鉴权或会话路由边界时，补充离线验证并说明任何验证缺口。
