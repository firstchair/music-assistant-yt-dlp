"""Unit tests for YouTube URL parsing helpers."""

from __future__ import annotations

from youtube_provider.url_utils import resolve_youtube_search_target


def test_resolve_video_url() -> None:
    """Resolve a standard YouTube video URL."""
    assert resolve_youtube_search_target("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == (
        "track",
        "dQw4w9WgXcQ",
    )


def test_resolve_playlist_url() -> None:
    """Resolve a standard YouTube playlist URL."""
    assert resolve_youtube_search_target(
        "https://www.youtube.com/playlist?list=PLUmRr21IDW9WCW87FnbWAbIwwZHbf-lAz"
    ) == ("playlist", "PLUmRr21IDW9WCW87FnbWAbIwwZHbf-lAz")


def test_resolve_video_url_with_list_param() -> None:
    """Do not treat a watch URL with list parameters as a playlist URL."""
    assert resolve_youtube_search_target(
        "https://www.youtube.com/watch?v=7t_ohlqvtaI&list=PLUmRr21IDW9WCW87FnbWAbIwwZHbf-lAz&index=1&pp=iAQB8AUBsAgC"
    ) == ("track", "7t_ohlqvtaI")


def test_resolve_shortened_video_url() -> None:
    """Resolve a shortened youtu.be video URL."""
    assert resolve_youtube_search_target("https://youtu.be/dQw4w9WgXcQ?t=42") == (
        "track",
        "dQw4w9WgXcQ",
    )


def test_resolve_text_query_returns_none() -> None:
    """Non-URL text should not be treated as a direct media target."""
    assert resolve_youtube_search_target("never gonna give you up") is None


# Hieronder: de vormen die alleen onze fork herkent (commit 4a44e9c).


def test_resolve_music_youtube_urls() -> None:
    """Links van music.youtube.com werken net als die van www.youtube.com."""
    assert resolve_youtube_search_target(
        "https://music.youtube.com/watch?v=dQw4w9WgXcQ&si=abc"
    ) == ("track", "dQw4w9WgXcQ")
    assert resolve_youtube_search_target(
        "https://music.youtube.com/playlist?list=OLAK5uy_kGfW6k2xGc8mJ9Zq0wQ8lZQxYzAbCdEfG"
    ) == ("playlist", "OLAK5uy_kGfW6k2xGc8mJ9Zq0wQ8lZQxYzAbCdEfG")


def test_resolve_video_path_forms() -> None:
    """Shorts-, live- en embed-links wijzen naar een video."""
    for path in ("shorts", "live", "embed", "v"):
        assert resolve_youtube_search_target(
            f"https://www.youtube.com/{path}/dQw4w9WgXcQ?feature=share"
        ) == ("track", "dQw4w9WgXcQ"), path


def test_resolve_url_without_scheme() -> None:
    """Een link zonder https:// werkt ook."""
    assert resolve_youtube_search_target("music.youtube.com/watch?v=dQw4w9WgXcQ") == (
        "track",
        "dQw4w9WgXcQ",
    )


def test_resolve_url_with_slashes_replaced_by_spaces() -> None:
    """MA maakt van elke "/" een spatie; zo'n zoekvraag wordt hersteld."""
    assert resolve_youtube_search_target("https:  youtu.be dQw4w9WgXcQ") == (
        "track",
        "dQw4w9WgXcQ",
    )
    assert resolve_youtube_search_target(
        "https:  www.youtube.com playlist?list=PLUmRr21IDW9WCW87FnbWAbIwwZHbf-lAz"
    ) == ("playlist", "PLUmRr21IDW9WCW87FnbWAbIwwZHbf-lAz")


def test_resolve_bare_ids() -> None:
    """Een losse video- of playlist-id wordt herkend."""
    assert resolve_youtube_search_target("dQw4w9WgXcQ") == ("track", "dQw4w9WgXcQ")
    assert resolve_youtube_search_target("7t_ohlqvtaI") == ("track", "7t_ohlqvtaI")
    assert resolve_youtube_search_target("PLUmRr21IDW9WCW87FnbWAbIwwZHbf-lAz") == (
        "playlist",
        "PLUmRr21IDW9WCW87FnbWAbIwwZHbf-lAz",
    )


def test_plain_eleven_letter_word_is_not_a_video_id() -> None:
    """Een gewoon woord van 11 letters blijft een normale zoekvraag."""
    assert resolve_youtube_search_target("Voorleesboe") is None
    assert resolve_youtube_search_target("voorleesboe") is None


def test_invalid_video_id_in_url_returns_none() -> None:
    """Een watch-link met een kapotte id wordt niet als video gezien."""
    assert resolve_youtube_search_target("https://www.youtube.com/watch?v=abc") is None
    assert resolve_youtube_search_target("https://youtu.be/") is None
