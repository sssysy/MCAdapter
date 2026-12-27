from gsuid_core.sv import Plugins
from gsuid_core.server import on_core_start, on_core_shutdown
from gsuid_core.webconsole.app_app import app

from .config import config_store
from .transport.reverse import mount_reverse_routes
from .transport.session import session_manager

Plugins(name="MCAdapter", force_prefix=["mcqq"], allow_empty_prefix=False)

mount_reverse_routes(
    app,
    config_store.load_ws_path_for_mount(),
    session_manager,
    config_store,
)

# 显式导入 api 供 Core 的 bind_meta_plugin_facade 挂载短别名
from . import (  # noqa: E402, F401
    api as api,
    commands as commands,
)


@on_core_start
async def _on_mcadapter_start() -> None:
    await config_store.load()
    await session_manager.start()


@on_core_shutdown
async def _on_mcadapter_shutdown() -> None:
    await session_manager.stop()
