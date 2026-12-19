"""Tests voor de yt-dlp-helpers die alleen onze fork heeft."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any, Self

import pytest

from youtube_provider.helpers import (
    MAX_AVAILABILITY_WAIT,
    extract_channel_playlists,
    extract_channel_videos,
    extract_stream_or_live,
    search_yt,
    seconds_until_available,
)


class DownloadError(Exception):
    """Vervanger van yt_dlp.utils.DownloadError."""


def fake_yt_dlp(result: Any) -> SimpleNamespace:
    """Maak een nep-yt_dlp-module waarvan extract_info ``result`` teruggeeft of opwerpt."""

    class FakeYoutubeDL:
        def __init__(self, opts: dict[str, Any]) -> None:
            self.opts = opts

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def extract_info(self, url: str, download: bool = False) -> Any:
            if isinstance(result, Exception):
                raise result
            return result

    return SimpleNamespace(
        YoutubeDL=FakeYoutubeDL,
        utils=SimpleNamespace(DownloadError=DownloadError),
    )


def test_search_yt_skips_channel_and_playlist_entries() -> None:
    """Zoeken geeft alleen video's terug, geen kanalen of playlists."""
    yt_dlp = fake_yt_dlp(
        {
            "entries": [
                {"id": "dQw4w9WgXcQ", "ie_key": "Youtube"},
                {"id": "UC123", "ie_key": "YoutubeTab"},
                {"id": "7t_ohlqvtaI"},
            ]
        }
    )

    entries = search_yt(yt_dlp, {}, "query", 5)

    assert [e["id"] for e in entries] == ["dQw4w9WgXcQ", "7t_ohlqvtaI"]


def test_search_yt_without_result_returns_empty_list() -> None:
    """Geen antwoord van yt-dlp geeft een lege lijst."""
    assert search_yt(fake_yt_dlp(None), {}, "query", 5) == []


@pytest.mark.parametrize("extract", [extract_channel_videos, extract_channel_playlists])
def test_channel_without_tab_returns_empty_list(extract: Any) -> None:
    """Een kanaal zonder video- of playlist-tab geeft een lege lijst, geen fout."""
    error = DownloadError("ERROR: [youtube:tab] UC123: This channel does not have a videos tab")

    assert extract(fake_yt_dlp(error), {}, "UC123", 10) == []


@pytest.mark.parametrize("extract", [extract_channel_videos, extract_channel_playlists])
def test_channel_other_errors_are_raised(extract: Any) -> None:
    """Andere fouten van yt-dlp komen gewoon door."""
    with pytest.raises(DownloadError):
        extract(fake_yt_dlp(DownloadError("HTTP Error 429")), {}, "UC123", 10)


def test_seconds_until_available_without_timestamp() -> None:
    """Zonder available_at hoeft er niet gewacht te worden."""
    assert seconds_until_available({}) == 0.0
    assert seconds_until_available({"available_at": None}) == 0.0


def test_seconds_until_available_in_the_future() -> None:
    """Een tijdstip in de toekomst geeft de resterende wachttijd."""
    wait = seconds_until_available({"available_at": time.time() + 5})

    assert 4.0 < wait <= 5.0


def test_seconds_until_available_in_the_past() -> None:
    """Een tijdstip in het verleden geeft 0."""
    assert seconds_until_available({"available_at": time.time() - 10}) == 0.0


def test_seconds_until_available_is_capped() -> None:
    """Een onzinnig ver tijdstip mag het afspelen niet lang ophouden."""
    assert seconds_until_available({"available_at": time.time() + 3600}) == MAX_AVAILABILITY_WAIT


def test_seconds_until_available_ignores_bad_values() -> None:
    """Een waarde die geen getal is, wordt genegeerd."""
    assert seconds_until_available({"available_at": "soon"}) == 0.0


def test_extract_stream_prefers_given_format_id() -> None:
    """Voor een nieuwe URL midden in een stream: hetzelfde formaat, niet het favoriete."""
    formats = [
        {"format_id": "251", "url": "https://example.com/251"},
        {"format_id": "140", "url": "https://example.com/140"},
    ]
    yt_dlp = fake_yt_dlp({"formats": formats})

    assert extract_stream_or_live(yt_dlp, {}, "dQw4w9WgXcQ")["format_id"] == "251"
    chosen = extract_stream_or_live(yt_dlp, {}, "dQw4w9WgXcQ", format_id="140")
    assert chosen["format_id"] == "140"
    assert chosen["is_live"] is False
