from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Event

from .config import ServerMode, ServerConfig, config_store
from .transport.session import session_manager

sv_admin = SV("MCAdapter管理", pm=0, priority=5)


def _mask_token(token: str) -> str:
    return "已设置" if token else "未设置"


def _parse_mode(raw: str) -> ServerMode | None:
    if raw == "forward":
        return "forward"
    if raw == "reverse":
        return "reverse"
    return None


def _normalize_optional_arg(raw: str) -> str:
    return "" if raw == "-" else raw


@sv_admin.on_command("状态", block=True)
async def cmd_status(bot: Bot, ev: Event) -> None:
    cfg = config_store.get()
    statuses = session_manager.list_statuses(cfg.servers)
    connected_count = sum(1 for item in statuses if item.connected)
    enabled_count = sum(1 for item in statuses if item.enabled)
    mounted_path = config_store.mounted_ws_path
    lines = [
        "MCAdapter 运行状态",
        f"- 配置服务器: {len(statuses)}（启用 {enabled_count}）",
        f"- 运行会话 / 已连接: {connected_count}",
        f"- 反向 WS 路径: {mounted_path}",
        f"- chat_image_cicode: {'开启' if cfg.chat_image_cicode else '关闭'}",
    ]
    if cfg.ws_path != mounted_path:
        lines.append(f"- 提示: 配置中的 ws_path 为 {cfg.ws_path}，需重启 GsCore 生效")
    await bot.send("\n".join(lines))


@sv_admin.on_command("列表", block=True)
async def cmd_list(bot: Bot, ev: Event) -> None:
    cfg = config_store.get()
    if not cfg.servers:
        await bot.send("当前未配置任何服务器。")
        return

    lines = ["已配置服务器列表:"]
    for srv in cfg.servers:
        connected = session_manager.is_connected(srv.bot_id)
        version_text = srv.mc_version if srv.mc_version else "自动"
        lines.append(
            f"- {srv.bot_id} | mode={srv.mode} | name={srv.server_name} | "
            f"enabled={'启用' if srv.enabled else '禁用'} | "
            f"connected={'已连接' if connected else '未连接'} | "
            f"mc_version={version_text} | token={_mask_token(srv.access_token)}"
        )
    await bot.send("\n".join(lines))


@sv_admin.on_command("添加", block=True)
async def cmd_add(bot: Bot, ev: Event) -> None:
    parts = ev.text.strip().split()
    if len(parts) < 3 or len(parts) > 6:
        await bot.send("用法: mcqq添加 <bot_id> <reverse|forward> <server_name> [ws_url] [token] [mc_version]")
        return

    bot_id = parts[0]
    mode = _parse_mode(parts[1])
    if mode is None:
        await bot.send("添加失败: mode 必须为 forward 或 reverse")
        return

    server_name = parts[2]
    ws_url = _normalize_optional_arg(parts[3]) if len(parts) >= 4 else ""
    access_token = _normalize_optional_arg(parts[4]) if len(parts) >= 5 else ""
    mc_version = _normalize_optional_arg(parts[5]) if len(parts) >= 6 else ""

    candidate = ServerConfig(
        bot_id=bot_id,
        mode=mode,
        server_name=server_name,
        ws_url=ws_url,
        access_token=access_token,
        enabled=True,
        mc_version=mc_version,
    )
    try:
        saved = await config_store.add_server(candidate)
    except ValueError as exc:
        await bot.send(f"添加失败: {exc}")
        return
    except OSError:
        logger.warning(f"[MCAdapter] 添加服务器写入配置失败: bot_id={bot_id}")
        await bot.send("添加失败: 配置文件写入失败")
        return

    await session_manager.apply_config(config_store.get())
    version_text = saved.mc_version if saved.mc_version else "自动"
    await bot.send(
        f"已添加服务器 {saved.bot_id}（mode={saved.mode}, name={saved.server_name}, "
        f"mc_version={version_text}, token={_mask_token(saved.access_token)}）并已热生效。"
    )


@sv_admin.on_command("修改", block=True)
async def cmd_update(bot: Bot, ev: Event) -> None:
    parts = ev.text.strip().split(maxsplit=2)
    if len(parts) != 3:
        await bot.send("用法: mcqq修改 <bot_id> <server_name|mode|ws_url|access_token|mc_version|enabled> <value>")
        return

    bot_id, field_name, raw_value = parts
    try:
        if field_name == "server_name":
            updated = await config_store.update_server(bot_id, server_name=raw_value)
            detail = f"server_name={updated.server_name}"
        elif field_name == "mode":
            mode = _parse_mode(raw_value)
            if mode is None:
                await bot.send("修改失败: mode 必须为 forward 或 reverse")
                return
            updated = await config_store.update_server(bot_id, mode=mode)
            detail = f"mode={updated.mode}"
        elif field_name == "ws_url":
            updated = await config_store.update_server(bot_id, ws_url=_normalize_optional_arg(raw_value))
            detail = f"ws_url={updated.ws_url if updated.ws_url else '未设置'}"
        elif field_name == "access_token":
            updated = await config_store.update_server(
                bot_id,
                access_token=_normalize_optional_arg(raw_value),
            )
            detail = f"token={_mask_token(updated.access_token)}"
        elif field_name == "mc_version":
            updated = await config_store.update_server(
                bot_id,
                mc_version=_normalize_optional_arg(raw_value),
            )
            detail = f"mc_version={updated.mc_version if updated.mc_version else '自动'}"
        elif field_name == "enabled":
            if raw_value == "true":
                enabled = True
            elif raw_value == "false":
                enabled = False
            else:
                await bot.send("修改失败: enabled 必须为 true 或 false")
                return
            updated = await config_store.update_server(bot_id, enabled=enabled)
            detail = f"enabled={'启用' if updated.enabled else '禁用'}"
        else:
            await bot.send("修改失败: 不支持的字段，仅支持 server_name/mode/ws_url/access_token/mc_version/enabled")
            return
    except ValueError as exc:
        await bot.send(f"修改失败: {exc}")
        return
    except OSError:
        logger.warning(f"[MCAdapter] 修改服务器写入配置失败: bot_id={bot_id}")
        await bot.send("修改失败: 配置文件写入失败")
        return

    await session_manager.apply_config(config_store.get())
    await bot.send(f"已更新服务器 {updated.bot_id}（{detail}）并已热生效。")


@sv_admin.on_command("启用", block=True)
async def cmd_enable(bot: Bot, ev: Event) -> None:
    parts = ev.text.strip().split()
    if len(parts) != 1:
        await bot.send("用法: mcqq启用 <bot_id>")
        return
    bot_id = parts[0]
    try:
        updated = await config_store.set_server_enabled(bot_id, True)
    except ValueError as exc:
        await bot.send(f"启用失败: {exc}")
        return
    except OSError:
        logger.warning(f"[MCAdapter] 启用服务器写入配置失败: bot_id={bot_id}")
        await bot.send("启用失败: 配置文件写入失败")
        return

    await session_manager.apply_config(config_store.get())
    await bot.send(f"已启用服务器 {updated.bot_id} 并已热生效。")


@sv_admin.on_command("禁用", block=True)
async def cmd_disable(bot: Bot, ev: Event) -> None:
    parts = ev.text.strip().split()
    if len(parts) != 1:
        await bot.send("用法: mcqq禁用 <bot_id>")
        return
    bot_id = parts[0]
    try:
        updated = await config_store.set_server_enabled(bot_id, False)
    except ValueError as exc:
        await bot.send(f"禁用失败: {exc}")
        return
    except OSError:
        logger.warning(f"[MCAdapter] 禁用服务器写入配置失败: bot_id={bot_id}")
        await bot.send("禁用失败: 配置文件写入失败")
        return

    await session_manager.apply_config(config_store.get())
    await bot.send(f"已禁用服务器 {updated.bot_id} 并已热生效。")


@sv_admin.on_command("删除", block=True)
async def cmd_remove(bot: Bot, ev: Event) -> None:
    parts = ev.text.strip().split()
    if len(parts) != 1:
        await bot.send("用法: mcqq删除 <bot_id>")
        return
    bot_id = parts[0]
    try:
        removed = await config_store.remove_server(bot_id)
    except ValueError as exc:
        await bot.send(f"删除失败: {exc}")
        return
    except OSError:
        logger.warning(f"[MCAdapter] 删除服务器写入配置失败: bot_id={bot_id}")
        await bot.send("删除失败: 配置文件写入失败")
        return

    await session_manager.apply_config(config_store.get())
    await bot.send(f"已删除服务器 {removed.bot_id} 并已热生效。")


@sv_admin.on_command("重载", block=True)
async def cmd_reload(bot: Bot, ev: Event) -> None:
    try:
        cfg = await config_store.load()
    except ValueError as exc:
        await bot.send(f"重载失败: 配置校验未通过（{exc}）")
        return
    except OSError:
        logger.warning("[MCAdapter] 重载配置文件读取失败")
        await bot.send("重载失败: 配置文件读取失败")
        return

    await session_manager.apply_config(cfg)
    message = f"已重载配置并热生效（共 {len(cfg.servers)} 台服务器）。"
    if cfg.ws_path != config_store.mounted_ws_path:
        message += f"\n提示: 配置中的 ws_path 为 {cfg.ws_path}，与已挂载路径 {config_store.mounted_ws_path} 不同，需重启 GsCore 生效。"
    await bot.send(message)
