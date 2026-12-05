"""Gedeelde testopzet: lichte stand-ins voor de Music Assistant-server.

De provider importeert een paar modules uit de MA-server zelf. Die server is
zwaar om te installeren, dus de tests zetten hier kleine vervangers in
``sys.modules``. ``music_assistant_models`` is wel echt geïnstalleerd.

Gebaseerd op de stubs uit darkzoul5/music-assistant-yt-dlp (branch
feature/yt-playlist-uri-search), hier naar één plek verplaatst zodat elke
test ze kan gebruiken.
"""

from __future__ import annotations

import sys
from types import ModuleType


def use_cache(*args, **kwargs):
    """Geef de functie ongewijzigd terug, zonder cache."""

    def decorator(func):
        return func

    return decorator


class MusicProvider:
    """Minimale vervanger van de MA-basisklasse voor providers."""


async def check_output(*args, **kwargs):
    """Doe alsof een los proces goed afliep."""
    return 0, b""


async def install_package(*args, **kwargs):
    """Installeer niets tijdens tests."""


def _module(name: str, *, package: bool = False, **attrs) -> ModuleType:
    module = ModuleType(name)
    if package:
        module.__path__ = []
    for key, value in attrs.items():
        setattr(module, key, value)
    return module


_STUBS = {
    "music_assistant": _module("music_assistant", package=True),
    "music_assistant.constants": _module("music_assistant.constants", VERBOSE_LOG_LEVEL=5),
    "music_assistant.controllers": _module("music_assistant.controllers", package=True),
    "music_assistant.controllers.cache": _module(
        "music_assistant.controllers.cache", use_cache=use_cache
    ),
    "music_assistant.helpers": _module("music_assistant.helpers", package=True),
    "music_assistant.helpers.process": _module(
        "music_assistant.helpers.process", check_output=check_output
    ),
    "music_assistant.helpers.util": _module(
        "music_assistant.helpers.util", install_package=install_package
    ),
    "music_assistant.models": _module("music_assistant.models", package=True),
    "music_assistant.models.music_provider": _module(
        "music_assistant.models.music_provider", MusicProvider=MusicProvider
    ),
}

for _name, _stub in _STUBS.items():
    sys.modules.setdefault(_name, _stub)
    parent, _, child = _name.rpartition(".")
    if parent:
        setattr(sys.modules[parent], child, sys.modules[_name])
