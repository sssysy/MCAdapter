from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from .config import config_store
from .transport.session import session_manager

sv_admin = SV("MCAdapter管理", pm=0, priority=5)


def _mask_token(token: str) -> str:
    return "已设置" if token else "未设置"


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
        "- 服务器配置请在 WebConsole 插件配置页修改并点击「应用并重载连接」",
    ]
    if cfg.ws_path != mounted_path:
        lines.append(f"- 提示: 配置中的 ws_path 为 {cfg.ws_path}，需重启 GsCore 生效")
    await bot.send("\n".join(lines))


@sv_admin.on_command("列表", block=True)
async def cmd_list(bot: Bot, ev: Event) -> None:
    cfg = config_store.get()
    if not cfg.servers:
        await bot.send("当前未配置任何服务器，请在 WebConsole 插件配置页添加并点击「应用并重载连接」。")
        return

    lines = ["已配置服务器列表:"]
    for srv in cfg.servers:
        connected = session_manager.is_connected(srv.bot_id)
        detected = session_manager.get_cached_mc_version(srv.bot_id)
        version_text = ".".join(str(part) for part in detected) if detected is not None else "未探测"
        lines.append(
            f"- {srv.bot_id} | mode={srv.mode} | name={srv.server_name} | "
            f"enabled={'启用' if srv.enabled else '禁用'} | "
            f"connected={'已连接' if connected else '未连接'} | "
            f"cicode={'开启' if srv.chat_image_cicode else '关闭'} | "
            f"mc_version={version_text} | token={_mask_token(srv.access_token)}"
        )
    await bot.send("\n".join(lines))


@sv_admin.on_command("重载", block=True)
async def cmd_reload(bot: Bot, ev: Event) -> None:
    cfg = await config_store.load(reload_disk=True)
    await session_manager.apply_config(cfg)
    message = f"已重载配置并热生效（共 {len(cfg.servers)} 台服务器）。"
    if config_store.last_errors:
        message += f"\n跳过异常条目（{len(config_store.last_errors)}）：" + "；".join(config_store.last_errors[:3])
    if cfg.ws_path != config_store.mounted_ws_path:
        message += f"\n提示: 配置中的 ws_path 为 {cfg.ws_path}，与已挂载路径 {config_store.mounted_ws_path} 不同，需重启 GsCore 生效。"
    await bot.send(message)
