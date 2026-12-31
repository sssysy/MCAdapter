from __future__ import annotations

from typing import Literal, TypeAlias
from dataclasses import dataclass

McVersion: TypeAlias = tuple[int, int, int]
MessageInput: TypeAlias = str | dict[str, object] | list[object]


@dataclass(frozen=True)
class QueqiaoRequest:
    api: str
    data: dict[str, object] | None = None
    echo: str | None = None


@dataclass(frozen=True)
class QueqiaoResponse:
    api: str | None
    code: int
    post_type: str
    status: str
    message: str
    data: object
    echo: str | None


@dataclass(frozen=True)
class OutboundAction:
    api: str
    data: dict[str, object]


@dataclass(frozen=True)
class EventMetaInfo:
    server_type: str
    server_version: str


@dataclass(frozen=True)
class ServerStatus:
    bot_id: str
    server_name: str
    mode: Literal["forward", "reverse"]
    enabled: bool
    connected: bool
    chat_image_cicode: bool = False


@dataclass(frozen=True)
class PlayerModel:
    nickname: str | None = None
    uuid: str | None = None
    address: str | None = None
    health: float | None = None
    max_health: float | None = None
    experience_level: int | None = None
    experience_progress: float | None = None
    total_experience: int | None = None
    is_op: bool | None = None
    walk_speed: float | None = None
    x: float | None = None
    y: float | None = None
    z: float | None = None


@dataclass(frozen=True)
class PlayerSummaryModel:
    nickname: str
    uuid: str | None = None


@dataclass(frozen=True)
class TranslateModel:
    key: str | None = None
    args: list[TranslateModel] | None = None
    text: str = ""


@dataclass(frozen=True)
class AchievementDisplayModel:
    title: TranslateModel | None = None
    description: TranslateModel | None = None
    frame: str | None = None


@dataclass(frozen=True)
class AchievementModel:
    key: str
    display: AchievementDisplayModel | None = None
    translation: TranslateModel | None = None
