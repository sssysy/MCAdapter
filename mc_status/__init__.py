from pathlib import Path

from PIL import Image

from gsuid_core.status.plugin_status import register_status

from ..config import config_store
from ..transport.session import session_manager


def _load_plugin_icon() -> Image.Image:
    icon_path = Path(__file__).resolve().parent.parent / "ICON.png"
    with Image.open(icon_path) as image:
        return image.convert("RGBA")


async def get_enabled_connection_count() -> int:
    statuses = session_manager.list_statuses(config_store.get().servers)
    return sum(1 for item in statuses if item.enabled)


async def get_connection_count() -> int:
    return len(config_store.get().servers)


async def get_online_connection_count() -> int:
    statuses = session_manager.list_statuses(config_store.get().servers)
    return sum(1 for item in statuses if item.connected)


register_status(
    _load_plugin_icon(),
    "MCAdapter",
    {
        "启用连接": get_enabled_connection_count,
        "连接个数": get_connection_count,
        "在线连接": get_online_connection_count,
    },
)
