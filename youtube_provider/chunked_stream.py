"""Een googlevideo-stream ophalen in begrensde Range-stukken.

Music Assistant liet ffmpeg de stream-URL eerst zelf openen (``StreamType.HTTP``).
ffmpeg vraagt dan één open Range (``bytes=0-``) en verbindt alleen opnieuw bij
een 5xx of 429. Kapt googlevideo een URL halverwege af (een 403 voor alles na
ongeveer de eerste minuut), dan stopt het nummer daar.

Deze module haalt de bytes zelf op, in stukken van ``STREAM_CHUNK_SIZE``:

- Een 403 op een groot stuk: het stuk wordt gehalveerd tot ``STREAM_CHUNK_FLOOR``.
- Een 403 op de ondergrens: de URL zelf serveert niet meer. De aanroeper haalt
  een nieuwe URL op en de stream gaat verder bij dezelfde byte, maximaal
  ``MAX_STREAM_URL_REFRESHES`` keer op rij zonder voortgang.
- Een netwerkfout of 5xx: opnieuw proberen vanaf de laatste byte, maximaal
  ``MAX_STREAM_RETRIES`` keer op rij zonder voortgang.

Werkwijze overgenomen van sproft/ytmusic-free-provider (PR #94), niet de code.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from urllib.parse import parse_qs, urlparse

import aiohttp
from music_assistant_models.errors import UnplayableMediaError

from .constants import (
    MAX_STREAM_RETRIES,
    MAX_STREAM_URL_REFRESHES,
    STREAM_CHUNK_FLOOR,
    STREAM_CHUNK_SIZE,
    STREAM_RETRY_DELAY,
    STREAM_YIELD_SIZE,
)

# Geeft voor (byte, poging) een nieuwe URL met headers terug, voor hetzelfde bestand.
RefreshUrl = Callable[[int, int], Awaitable[tuple[str, dict[str, str]]]]

# Geen totale time-out: als Music Assistant even niet leest (buffer vol), staat
# het verzoek stil en dat is geen fout. Alleen verbinden en lezen zijn begrensd.
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=30)


def stream_encode(url: str | None) -> tuple[str, str, str] | None:
    """Geef ``(itag, clen, lmt)`` van een googlevideo-URL terug.

    Formaat, lengte in bytes en de tijdstempel van de encode. Twee URL's met
    dezelfde drie waarden serveren hetzelfde bestand, byte voor byte. Alleen
    dan mag een stream halverwege van de ene URL naar de andere. None als een
    van de drie ontbreekt: zo'n URL wordt nooit aan een andere vastgeplakt.
    """
    query = parse_qs(urlparse(url or "").query)
    encode = tuple(query.get(key, [""])[0] for key in ("itag", "clen", "lmt"))
    return encode if all(encode) else None  # type: ignore[return-value]


def content_range_total(value: str | None) -> int | None:
    """Lees de totale lengte uit een ``Content-Range``-header (``bytes 0-9/1234``)."""
    if not value or "/" not in value:
        return None
    total = value.rsplit("/", 1)[1].strip()
    return int(total) if total.isdigit() else None


async def iter_stream_chunks(
    session: aiohttp.ClientSession,
    url: str,
    headers: dict[str, str],
    refresh: RefreshUrl,
    *,
    item_id: str,
    logger: logging.Logger,
) -> AsyncGenerator[bytes, None]:
    """Stream het bestand achter ``url`` vanaf byte 0, in begrensde stukken.

    Het einde van het bestand blijkt uit de totale lengte in de eerste
    ``Content-Range``, of uit een stuk dat korter terugkomt dan gevraagd.

    :param session: De aiohttp-sessie van Music Assistant.
    :param url: De googlevideo-URL.
    :param headers: Headers van yt-dlp voor dit formaat (User-Agent enz.).
    :param refresh: Haalt een nieuwe URL op als deze niet meer serveert.
    :param item_id: Video-ID, alleen voor logregels en foutmeldingen.
    :param logger: Logger van de provider.
    """
    chunk_size = STREAM_CHUNK_SIZE
    pos = 0
    total: int | None = None
    # Nieuwe URL's en netwerkfouten sinds de stream voor het laatst vooruit ging.
    refreshes = 0
    failures = 0
    while total is None or pos < total:
        end = pos + chunk_size - 1
        if total is not None:
            end = min(end, total - 1)
        request_headers = {**headers, "Range": f"bytes={pos}-{end}"}
        status: int | None = None
        received = 0
        try:
            async with session.get(
                url, headers=request_headers, timeout=REQUEST_TIMEOUT
            ) as response:
                status = response.status
                if status == 416:
                    # Gevraagd voorbij het einde: alles is al binnen.
                    return
                if status != 403:
                    response.raise_for_status()
                    if total is None and status == 206:
                        total = content_range_total(response.headers.get("Content-Range"))
                    # Een 200 negeert de Range en stuurt het hele bestand vanaf
                    # byte 0. Wat al binnen is, slaan we dan over.
                    skip = pos if status == 200 else 0
                    async for part in response.content.iter_chunked(STREAM_YIELD_SIZE):
                        if skip:
                            if len(part) <= skip:
                                skip -= len(part)
                                continue
                            part = part[skip:]
                            skip = 0
                        received += len(part)
                        yield part
                    if status == 206 and not received:
                        # Een leeg stuk midden in het bestand is geen einde; zonder
                        # deze check zou de lus eindeloos hetzelfde stuk vragen.
                        msg = f"leeg antwoord op bytes {pos}-{end}"
                        raise aiohttp.ClientPayloadError(msg)
        except (aiohttp.ClientError, TimeoutError) as err:
            # Wat al doorgegeven is, blijft doorgegeven: verder vanaf daar.
            pos += received
            if received:
                failures = 0
                refreshes = 0
            failures += 1
            if failures > MAX_STREAM_RETRIES:
                msg = (
                    f"stream van {item_id} brak {MAX_STREAM_RETRIES + 1} keer op rij af "
                    f"bij byte {pos}: {err!r}"
                )
                raise UnplayableMediaError(msg) from err
            logger.debug(
                "Stream van %s brak af bij byte %d (%r); poging %d van %d",
                item_id,
                pos,
                err,
                failures,
                MAX_STREAM_RETRIES,
            )
            await asyncio.sleep(STREAM_RETRY_DELAY * failures)
            continue

        if status == 403:
            if chunk_size > STREAM_CHUNK_FLOOR:
                # De grens op de grootte van een verzoek is al eens verschoven.
                # Er is nog niets doorgegeven, dus kleiner opnieuw is veilig.
                chunk_size = max(chunk_size // 2, STREAM_CHUNK_FLOOR)
                logger.debug(
                    "403 op bytes %d-%d van %s; opnieuw met stukken van %d bytes",
                    pos,
                    end,
                    item_id,
                    chunk_size,
                )
                continue
            # Ook de ondergrens geeft 403: de URL serveert niet meer.
            if refreshes >= MAX_STREAM_URL_REFRESHES:
                msg = (
                    f"googlevideo gaf 403 op bytes {pos}-{end} van {item_id}, ook bij "
                    f"stukken van {STREAM_CHUNK_FLOOR} bytes en na {refreshes} nieuwe URL's"
                )
                raise UnplayableMediaError(msg)
            refreshes += 1
            logger.info(
                "Stream-URL van %s serveert niet meer vanaf byte %d; nieuwe URL ophalen "
                "(poging %d van %d)",
                item_id,
                pos,
                refreshes,
                MAX_STREAM_URL_REFRESHES,
            )
            url, headers = await refresh(pos, refreshes)
            chunk_size = STREAM_CHUNK_SIZE
            continue

        if received:
            refreshes = 0
            failures = 0
        if status == 200:
            # Het hele bestand kwam in één antwoord binnen.
            return
        if received < end - pos + 1:
            # Korter dan gevraagd: of het bestand is op, of de verbinding viel
            # weg. Content-Range zegt welke van de twee; zonder die lengte telt
            # kort als klaar.
            if total is None or pos + received >= total:
                return
            pos += received
            continue
        pos = end + 1
