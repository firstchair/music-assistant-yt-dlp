"""Tests voor het ophalen van een stream in begrensde Range-stukken."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Self
from unittest.mock import Mock

import aiohttp
import pytest
from music_assistant_models.enums import MediaType, StreamType
from music_assistant_models.errors import UnplayableMediaError
from music_assistant_models.streamdetails import StreamDetails

from youtube_provider import chunked_stream
from youtube_provider import provider as provider_module
from youtube_provider.chunked_stream import (
    content_range_total,
    iter_stream_chunks,
    stream_encode,
)
from youtube_provider.constants import (
    MAX_STREAM_RETRIES,
    MAX_STREAM_URL_REFRESHES,
    STREAM_CHUNK_FLOOR,
    STREAM_CHUNK_SIZE,
)
from youtube_provider.provider import YouTubeProvider

MIB = 1024 * 1024
LOGGER = logging.getLogger("test")
# Bytes met een patroon, zodat een verkeerd aan elkaar geplakt stuk opvalt.
BODY = bytes(i % 251 for i in range(int(3.5 * MIB)))


def make_url(name: str, body: bytes = BODY, itag: str = "251", lmt: str = "1700000000") -> str:
    """Een googlevideo-achtige URL met itag, clen en lmt."""
    return (
        f"https://rr1.googlevideo.com/videoplayback?id={name}&itag={itag}"
        f"&clen={len(body)}&lmt={lmt}&expire=9999999999"
    )


@dataclass
class FakeFile:
    """Hoe de nep-server één URL serveert."""

    body: bytes
    # Grootste Range die nog 206 geeft; groter geeft 403.
    max_range: int | None = None
    # Alles vanaf deze byte geeft 403, hoe klein het verzoek ook is.
    cap: int | None = None
    # Verbinding valt weg na zoveel bytes, bij de eerste N verzoeken.
    drop_after: int | None = None
    drops_left: int = 0
    # Negeer de Range en stuur altijd het hele bestand (200).
    ignore_range: bool = False


@dataclass
class FakeResponse:
    """Genoeg van een aiohttp-antwoord voor iter_stream_chunks."""

    status: int
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)
    drop_after: int | None = None

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise aiohttp.ClientResponseError(Mock(), (), status=self.status)

    @property
    def content(self) -> FakeResponse:
        return self

    async def iter_chunked(self, size: int):
        sent = 0
        for start in range(0, len(self.body), size):
            part = self.body[start : start + size]
            if self.drop_after is not None and sent + len(part) > self.drop_after:
                part = part[: self.drop_after - sent]
                if part:
                    yield part
                raise aiohttp.ClientPayloadError("verbinding weg")
            sent += len(part)
            yield part

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


class FakeGoogleVideo:
    """Nep-aiohttp-sessie die googlevideo nadoet."""

    def __init__(self, files: dict[str, FakeFile]) -> None:
        self.files = files
        self.requests: list[tuple[str, str | None]] = []

    def get(self, url: str, headers: dict[str, str], timeout: object = None) -> FakeResponse:
        rng = headers.get("Range")
        self.requests.append((url, rng))
        spec = self.files[url]
        body = spec.body
        if spec.ignore_range or rng is None:
            return FakeResponse(200, body)
        start_s, end_s = rng.removeprefix("bytes=").split("-")
        start = int(start_s)
        end = min(int(end_s), len(body) - 1)
        if start >= len(body):
            return FakeResponse(416)
        if spec.max_range is not None and int(end_s) - start + 1 > spec.max_range:
            return FakeResponse(403)
        if spec.cap is not None and end >= spec.cap:
            return FakeResponse(403)
        drop = None
        if spec.drop_after is not None and spec.drops_left > 0:
            spec.drops_left -= 1
            drop = spec.drop_after
        return FakeResponse(
            206,
            body[start : end + 1],
            {"Content-Range": f"bytes {start}-{end}/{len(body)}"},
            drop_after=drop,
        )


def no_refresh(pos: int, attempt: int):
    raise AssertionError(f"onverwacht een nieuwe URL gevraagd bij byte {pos}")


async def collect(session: FakeGoogleVideo, url: str, refresh=no_refresh) -> bytes:
    out = bytearray()
    async for part in iter_stream_chunks(
        session, url, {"User-Agent": "test"}, refresh, item_id="abc", logger=LOGGER
    ):
        out += part
    return bytes(out)


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """Geen echte wachttijd tussen pogingen."""
    monkeypatch.setattr(chunked_stream, "STREAM_RETRY_DELAY", 0)


# --- kleine helpers ---


def test_stream_encode_reads_itag_clen_lmt() -> None:
    assert stream_encode(make_url("a")) == ("251", str(len(BODY)), "1700000000")


def test_stream_encode_none_without_all_fields() -> None:
    assert stream_encode("https://rr1.googlevideo.com/videoplayback?itag=251&clen=10") is None
    assert stream_encode(None) is None


def test_content_range_total() -> None:
    assert content_range_total("bytes 0-9/1234") == 1234
    assert content_range_total("bytes 0-9/*") is None
    assert content_range_total(None) is None


# --- de stream zelf ---


def test_plain_stream_uses_bounded_ranges() -> None:
    """Een gewone stream komt heel binnen, in stukken van 1 MiB, nooit open."""
    url = make_url("a")
    session = FakeGoogleVideo({url: FakeFile(BODY)})

    assert asyncio.run(collect(session, url)) == BODY
    assert [rng for _, rng in session.requests] == [
        f"bytes=0-{MIB - 1}",
        f"bytes={MIB}-{2 * MIB - 1}",
        f"bytes={2 * MIB}-{3 * MIB - 1}",
        f"bytes={3 * MIB}-{len(BODY) - 1}",
    ]


def test_shrinks_chunk_on_403() -> None:
    """Een 403 op een te groot stuk halveert het stuk, zonder nieuwe URL."""
    url = make_url("a")
    session = FakeGoogleVideo({url: FakeFile(BODY, max_range=256 * 1024)})

    assert asyncio.run(collect(session, url)) == BODY
    sizes = [int(r.split("-")[1]) - int(r[6:].split("-")[0]) + 1 for _, r in session.requests]
    assert sizes[:3] == [STREAM_CHUNK_SIZE, STREAM_CHUNK_SIZE // 2, STREAM_CHUNK_SIZE // 4]
    assert all(size <= 256 * 1024 for size in sizes[2:])


def test_capped_url_resumes_on_fresh_url() -> None:
    """Een afgekapte URL wordt vervangen; de stream gaat verder bij dezelfde byte."""
    cap = int(1.5 * MIB)
    capped, fresh = make_url("capped"), make_url("fresh")
    session = FakeGoogleVideo({capped: FakeFile(BODY, cap=cap), fresh: FakeFile(BODY)})
    calls: list[tuple[int, int]] = []

    async def refresh(pos: int, attempt: int):
        calls.append((pos, attempt))
        return fresh, {"User-Agent": "test"}

    assert asyncio.run(collect(session, capped, refresh)) == BODY
    assert calls == [(cap, 1)]
    # Na de nieuwe URL begint het eerste verzoek bij de byte waar het stopte.
    first_fresh = next(rng for url, rng in session.requests if url == fresh)
    assert first_fresh.startswith(f"bytes={cap}-")
    # Op de afgekapte URL is tot de ondergrens verkleind voor de nieuwe URL kwam.
    capped_sizes = [
        int(r.split("-")[1]) - int(r[6:].split("-")[0]) + 1
        for url, r in session.requests
        if url == capped and r.startswith(f"bytes={cap}-")
    ]
    assert capped_sizes[-1] == STREAM_CHUNK_FLOOR


def test_gives_up_after_max_refreshes() -> None:
    """Blijft elke nieuwe URL afgekapt, dan stopt de stream na het maximum."""
    cap = MIB
    files = {make_url(f"u{i}"): FakeFile(BODY, cap=cap) for i in range(10)}
    urls = list(files)
    session = FakeGoogleVideo(files)
    calls: list[int] = []

    async def refresh(pos: int, attempt: int):
        calls.append(attempt)
        return urls[attempt], {}

    received = bytearray()

    async def run() -> None:
        async for part in iter_stream_chunks(
            session, urls[0], {}, refresh, item_id="abc", logger=LOGGER
        ):
            received.extend(part)

    with pytest.raises(UnplayableMediaError, match="403"):
        asyncio.run(run())
    assert calls == list(range(1, MAX_STREAM_URL_REFRESHES + 1))
    # Alles tot de grens is wel doorgegeven.
    assert bytes(received) == BODY[:cap]


def test_refresh_count_resets_on_progress() -> None:
    """Brengt elke nieuwe URL voortgang, dan mag het vaker dan het maximum."""
    caps = [512 * 1024 * (i + 1) for i in range(MAX_STREAM_URL_REFRESHES + 2)]
    files = {make_url(f"u{i}"): FakeFile(BODY, cap=cap) for i, cap in enumerate(caps)}
    last = make_url("full")
    files[last] = FakeFile(BODY)
    urls = list(files)
    session = FakeGoogleVideo(files)
    calls: list[int] = []

    async def refresh(pos: int, attempt: int):
        calls.append(attempt)
        return urls[len(calls)], {}

    assert asyncio.run(collect(session, urls[0], refresh)) == BODY
    assert len(calls) == len(caps) > MAX_STREAM_URL_REFRESHES
    assert set(calls) == {1}


def test_network_error_resumes_from_last_byte() -> None:
    """Valt de verbinding weg, dan gaat de stream verder vanaf de laatste byte."""
    url = make_url("a")
    session = FakeGoogleVideo({url: FakeFile(BODY, drop_after=100_000, drops_left=2)})

    assert asyncio.run(collect(session, url)) == BODY
    ranges = [rng for _, rng in session.requests]
    assert ranges[0] == f"bytes=0-{MIB - 1}"
    assert ranges[1].startswith("bytes=100000-")


def test_gives_up_after_repeated_network_errors() -> None:
    """Steeds een fout zonder voortgang: opgeven na het maximum aantal pogingen."""
    url = make_url("a")
    session = FakeGoogleVideo({url: FakeFile(BODY, drop_after=0, drops_left=99)})

    with pytest.raises(UnplayableMediaError, match="brak"):
        asyncio.run(collect(session, url))
    assert len(session.requests) == MAX_STREAM_RETRIES + 1


def test_full_body_answer_skips_bytes_already_sent() -> None:
    """Negeert een nieuwe URL de Range (200), dan komen bytes niet dubbel door."""
    cap = int(1.5 * MIB)
    capped, fresh = make_url("capped"), make_url("fresh")
    session = FakeGoogleVideo(
        {capped: FakeFile(BODY, cap=cap), fresh: FakeFile(BODY, ignore_range=True)}
    )

    async def refresh(pos: int, attempt: int):
        return fresh, {}

    assert asyncio.run(collect(session, capped, refresh)) == BODY


# --- de provider ---


def stream_format(name: str, **extra) -> dict:
    return {
        "url": make_url(name),
        "format_id": "251",
        "audio_ext": "webm",
        "http_headers": {"User-Agent": f"ua-{name}"},
        "is_live": False,
        **extra,
    }


@pytest.fixture
def provider() -> YouTubeProvider:
    instance = object.__new__(YouTubeProvider)
    instance.domain = "youtube"
    instance.instance_id = "test_instance"
    instance.logger = LOGGER
    instance.mass = Mock()
    instance._yt_dlp = Mock()
    instance._file_cache = None
    instance._ydl_opts = dict
    return instance


def test_get_stream_details_vod_is_custom(
    provider: YouTubeProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Een VOD-track gaat via get_audio_stream, met wat nodig is voor een nieuwe URL."""
    monkeypatch.setattr(
        provider_module, "extract_stream_or_live", lambda *args: stream_format("first")
    )

    details = asyncio.run(provider.get_stream_details("dQw4w9WgXcQ", MediaType.TRACK))

    assert details.stream_type == StreamType.CUSTOM
    assert details.can_seek is False
    assert details.allow_seek is True
    assert details.data == {
        "url": make_url("first"),
        "headers": {"User-Agent": "ua-first"},
        "video_id": "dQw4w9WgXcQ",
        "format_id": "251",
    }


def test_get_stream_details_live_stays_hls(
    provider: YouTubeProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Een livestream blijft HLS."""
    live = {"is_live": True, "manifest_url": "https://example.com/live.m3u8", "title": "Live"}
    monkeypatch.setattr(provider_module, "extract_stream_or_live", lambda *args: live)

    details = asyncio.run(provider.get_stream_details("dQw4w9WgXcQ", MediaType.TRACK))

    assert details.stream_type == StreamType.HLS
    assert details.path == "https://example.com/live.m3u8"


def make_details(url: str, video_id: str = "dQw4w9WgXcQ") -> StreamDetails:
    return StreamDetails(
        provider="test_instance",
        item_id=video_id,
        audio_format=Mock(),
        stream_type=StreamType.CUSTOM,
        path=url,
        data={"url": url, "headers": {}, "video_id": video_id, "format_id": "251"},
    )


def test_get_audio_stream_switches_url_and_stores_it(
    provider: YouTubeProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    """De provider haalt een nieuwe URL op (zelfde formaat) en bewaart die voor spoelen."""
    cap = int(1.5 * MIB)
    capped, fresh = make_url("capped"), make_url("fresh")
    provider.mass.http_session = FakeGoogleVideo(
        {capped: FakeFile(BODY, cap=cap), fresh: FakeFile(BODY)}
    )
    asked: list[tuple] = []

    def fake_extract(yt_dlp, opts, video_id, format_id=None):
        asked.append((video_id, format_id))
        return stream_format("fresh")

    monkeypatch.setattr(provider_module, "extract_stream_or_live", fake_extract)
    details = make_details(capped)

    async def run() -> bytes:
        out = bytearray()
        async for part in provider.get_audio_stream(details):
            out += part
        return bytes(out)

    assert asyncio.run(run()) == BODY
    assert asked == [("dQw4w9WgXcQ", "251")]
    assert details.data["url"] == fresh
    assert details.data["headers"] == {"User-Agent": "ua-fresh"}
    assert details.path == fresh


def test_fresh_url_with_other_file_is_refused(
    provider: YouTubeProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Serveert de nieuwe URL een ander bestand, dan niet aan elkaar plakken."""
    capped = make_url("capped")
    provider.mass.http_session = FakeGoogleVideo({capped: FakeFile(BODY, cap=MIB)})
    other = stream_format("other", url=make_url("other", lmt="1800000000"))
    monkeypatch.setattr(provider_module, "extract_stream_or_live", lambda *args: other)
    details = make_details(capped)

    async def run() -> None:
        async for _ in provider.get_audio_stream(details):
            pass

    with pytest.raises(UnplayableMediaError, match="ander bestand"):
        asyncio.run(run())
    assert details.data["url"] == capped
