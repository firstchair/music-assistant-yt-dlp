"""Constants for the YouTube provider."""

from music_assistant_models.enums import ProviderFeature

CONF_API_KEY = "api_key"
CONF_COOKIES = "cookies"
CONF_PLAYLIST_LIMIT = "playlist_limit"
CONF_CACHE_ENABLED = "cache_enabled"
CONF_CACHE_DIR = "cache_dir"
CONF_CACHE_MAX_SIZE_MB = "cache_max_size_mb"
CONF_ACTION_CLEAR_CACHE = "clear_cache"
CONF_POT_SERVER_URL = "pot_server_url"

DEFAULT_PLAYLIST_LIMIT = 25
DEFAULT_CACHE_ENABLED = True
DEFAULT_CACHE_DIR = "/media/music-assistant-youtube-cache"
DEFAULT_CACHE_MAX_SIZE_MB = 2048  # 0 = unlimited
PREFETCH_AHEAD = 3

# bgutil PO token provider: yt-dlp plugin + the HTTP server it talks to (e.g. the
# "YT Music PO Token Generator" add-on, which publishes port 4416 on the host).
# The plugin's major version must match the server's.
POT_PLUGIN_REQUIREMENT = "bgutil-ytdlp-pot-provider>=2,<3"
DEFAULT_POT_SERVER_URL = "http://127.0.0.1:4416"

YT_DATA_API_BASE = "https://www.googleapis.com/youtube/v3"

YT_DOMAIN = "https://www.youtube.com"

# How long before a signed stream URL expires (in seconds). YouTube stream URLs
# carry an `expire` query parameter; we fall back to this default when it cannot
# be parsed from the URL.
DEFAULT_STREAM_URL_EXPIRATION = 3600

# How long before a live stream URL expires (shorter since HLS manifests refresh).
DEFAULT_LIVE_STREAM_URL_EXPIRATION = 300

# Een VOD-stream haalt de provider zelf op in begrensde Range-stukken, in plaats
# van ffmpeg de URL te laten openen (zie chunked_stream.py).
#
# googlevideo begrenst de grootte van één Range-verzoek. sproft/ytmusic-free-provider
# mat op 19 augustus 2026: 1 MiB geeft 206, 2 MiB geeft 403 (ANDROID_VR-client).
# 1 MiB is de grootste gemeten goede maat.
STREAM_CHUNK_SIZE = 1024 * 1024

# Bij een 403 halveert de stream het stuk tot deze ondergrens. Een 403 bij deze
# maat gaat niet meer over de grootte: dan serveert de URL zelf niet meer.
STREAM_CHUNK_FLOOR = 64 * 1024

# Sinds oktober 2026 serveert een deel van de googlevideo-URL's alleen de eerste
# minuut van het bestand en geeft daarna 403, hoe klein het verzoek ook is. Een
# nieuwe URL voor hetzelfde nummer serveert meestal wel het hele bestand. De
# stream haalt dan een nieuwe URL op en gaat verder bij dezelfde byte. Dit is
# het maximum aantal nieuwe URL's op rij zonder voortgang; daarna geeft hij op.
MAX_STREAM_URL_REFRESHES = 4

# Netwerkfouten (verbinding weg, time-out, 5xx) op rij zonder voortgang voordat
# de stream opgeeft. ffmpeg deed dit eerder zelf met -reconnect.
MAX_STREAM_RETRIES = 3
STREAM_RETRY_DELAY = 1.0  # seconden, keer het aantal pogingen

# Hoeveel bytes per yield naar Music Assistant gaan. Alleen een buffermaat; de
# HTTP-verzoeken blijven STREAM_CHUNK_SIZE groot.
STREAM_YIELD_SIZE = 64 * 1024

# yt-dlp live_status values that indicate an active live stream.
LIVE_STATUSES = {"is_live", "is_upcoming"}

SUPPORTED_FEATURES = {
    ProviderFeature.SEARCH,
    ProviderFeature.ARTIST_ALBUMS,
    ProviderFeature.ARTIST_TOPTRACKS,
}
