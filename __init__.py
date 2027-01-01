from gsuid_core.sv import Plugins
from gsuid_core.server import on_core_start, on_core_shutdown
from gsuid_core.utils.upload import register_bot_platform
from gsuid_core.webconsole.app_app import app
from gsuid_core.utils.plugins_config.button_action import ButtonReport, register_config_button

from .config import PLATFORM_BOT_ID, APPLY_BUTTON_ENDPOINT, config_store
from .transport.reverse import mount_reverse_routes
from .transport.session import session_manager

Plugins(name="MCAdapter", force_prefix=["mcqq"], allow_empty_prefix=False)

register_bot_platform(
    bot_id=PLATFORM_BOT_ID,
    display_name="我的世界",
    default_send_mode="base64",
    send_modes=("link", "base64", "link_local", "link_remote"),
    description="Minecraft（MCAdapter）出站图片发送方式；非 HTTP 图片将降级为 [图片] 文本",
    supports_markdown=False,
    supports_buttons=False,
    supports_template=False,
    plugin_name="MCAdapter",
)

mount_reverse_routes(
    app,
    config_store.load_ws_path_for_mount(),
    session_manager,
    config_store,
)


async def _apply_config_from_page(report: ButtonReport) -> None:
    cfg = await config_store.load(reload_disk=False)
    await session_manager.apply_config(cfg)
    statuses = session_manager.list_statuses(cfg.servers)
    enabled_count = sum(1 for item in statuses if item.enabled)
    connected_count = sum(1 for item in statuses if item.connected)
    skipped_count = len(config_store.last_errors)
    fields = {
        "enabled": str(enabled_count),
        "connected": str(connected_count),
        "skipped": str(skipped_count),
    }
    if skipped_count > 0:
        detail = "；".join(config_store.last_errors[:3])
        report.update(
            phase="error",
            progress=100,
            message=f"已应用 {len(cfg.servers)} 台服务器，跳过 {skipped_count} 条异常：{detail}",
            fields=fields,
        )
        return
    message = f"已热应用 {len(cfg.servers)} 台服务器（启用 {enabled_count}）"
    if cfg.ws_path != config_store.mounted_ws_path:
        message += f"；ws_path 已改为 {cfg.ws_path}，重启 GsCore 后生效"
    report.update(phase="success", progress=100, message=message, fields=fields)


register_config_button(APPLY_BUTTON_ENDPOINT, _apply_config_from_page)


def _register_backup_hints() -> None:
    try:
        from gsuid_core.utils.backup.hints import register_backup_path
    except ImportError:
        return
    register_backup_path(
        "MCAdapter",
        config_store.path,
        "config",
        "MCAdapter 适配器配置（正/反向 WS 与服务器列表）",
        default_selected=True,
    )


_register_backup_hints()

# 显式导入 api 供 Core 的 bind_meta_plugin_facade 挂载短别名
from . import (  # noqa: E402, F401
    api as api,
    commands as commands,
    help_menu as help_menu,
    mc_status as mc_status,
)


@on_core_start
async def _on_mcadapter_start() -> None:
    await config_store.load(reload_disk=False)
    await session_manager.start()


@on_core_shutdown
async def _on_mcadapter_shutdown() -> None:
    await session_manager.stop()
