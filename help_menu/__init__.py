from typing import NamedTuple
from pathlib import Path

import msgspec
import aiofiles
from PIL import Image

from gsuid_core.sv import SV, get_plugin_available_prefix
from gsuid_core.bot import Bot
from gsuid_core.pool import to_thread
from gsuid_core.models import Event
from gsuid_core.segment import MessageSegment
from gsuid_core.help.model import PluginHelp
from gsuid_core.help.utils import register_help
from gsuid_core.help.draw_new_plugin_help import get_new_help

_HELP_DIR = Path(__file__).resolve().parent
_HELP_DATA = _HELP_DIR / "help.json"
_TEXTURE_PATH = _HELP_DIR / "texture2d"
_ICON_PATH = _HELP_DIR / "icon_path"
_ICON = _HELP_DIR.parent / "ICON.png"
_PLUGIN_VERSION = "0.1.0"
_PREFIX = get_plugin_available_prefix("MCAdapter")

sv_mcadapter_help = SV("MCAdapter帮助", priority=5)


class _Textures(NamedTuple):
    icon: Image.Image
    banner: Image.Image
    bg: Image.Image
    cag: Image.Image
    item: Image.Image
    footer: Image.Image


def _open_rgba(path: Path) -> Image.Image:
    with Image.open(path) as img:
        return img.convert("RGBA")


def _load_sub_help() -> dict[str, PluginHelp]:
    return msgspec.json.decode(_HELP_DATA.read_bytes(), type=dict[str, PluginHelp])


async def _load_help_data() -> dict[str, PluginHelp]:
    async with aiofiles.open(_HELP_DATA, "rb") as file:
        raw = await file.read()
    return msgspec.json.decode(raw, type=dict[str, PluginHelp])


@to_thread
def _load_textures() -> _Textures:
    return _Textures(
        icon=_open_rgba(_ICON),
        banner=_open_rgba(_TEXTURE_PATH / "banner_bg.jpg"),
        bg=_open_rgba(_TEXTURE_PATH / "bg.png"),
        cag=_open_rgba(_TEXTURE_PATH / "cag_bg.png"),
        item=_open_rgba(_TEXTURE_PATH / "item.png"),
        footer=_open_rgba(_TEXTURE_PATH / "footer.png"),
    )


async def get_help(pm: int) -> str | bytes:
    textures = await _load_textures()
    return await get_new_help(
        plugin_name="MCAdapter",
        plugin_info={f"v{_PLUGIN_VERSION}": ""},
        plugin_icon=textures.icon,
        plugin_help=await _load_help_data(),
        plugin_prefix=_PREFIX,
        icon_path=_ICON_PATH,
        banner_bg=textures.banner,
        banner_sub_text="鹊桥 V2 协议适配器",
        banner_title_color=(18, 30, 48),
        banner_sub_color=(42, 62, 86),
        help_bg=textures.bg,
        cag_bg=textures.cag,
        item_bg=textures.item,
        footer=textures.footer,
        enable_cache=False,
        column=4,
        pm=pm,
    )


@sv_mcadapter_help.on_fullmatch("帮助", block=True)
async def send_mcadapter_help(bot: Bot, ev: Event) -> None:
    await bot.send(MessageSegment.image(await get_help(ev.user_pm)))


register_help(
    "MCAdapter",
    f"{_PREFIX}帮助",
    _open_rgba(_ICON),
    parent="MinecraftQueqiao",
    sub_help=_load_sub_help(),
    prefix=_PREFIX,
)
