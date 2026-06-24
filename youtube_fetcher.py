import html
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse
from xml.etree import ElementTree

import requests

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = float(os.getenv("YOUTUBE_FETCH_TIMEOUT_SECONDS", "12"))
MAX_RETRIES = int(os.getenv("YOUTUBE_FETCH_RETRIES", "3"))
CACHE_TTL_SECONDS = int(os.getenv("CHANNEL_PREVIEW_CACHE_SECONDS", "900"))


class ChannelFetchError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass
class CachedValue:
    expires_at: float
    value: dict[str, Any]


_cache: dict[str, CachedValue] = {}


def _now() -> float:
    return time.time()


def cache_get(key: str) -> dict[str, Any] | None:
    cached = _cache.get(key)
    if not cached:
        return None
    if cached.expires_at <= _now():
        _cache.pop(key, None)
        return None
    return cached.value


def cache_set(key: str, value: dict[str, Any], ttl_seconds: int = CACHE_TTL_SECONDS) -> None:
    _cache[key] = CachedValue(expires_at=_now() + ttl_seconds, value=value)


def normalize_channel_input(channel_url: str) -> str:
    value = channel_url.strip()
    if not value:
        raise ChannelFetchError("invalid_channel_url", "Please enter a YouTube channel URL.")

    if value.startswith("@"):
        return f"https://www.youtube.com/{value}"

    if value.startswith("youtube.com/"):
        return f"https://www.{value}"

    if value.startswith("www.youtube.com/"):
        return f"https://{value}"

    if not value.startswith(("http://", "https://")):
        return f"https://www.youtube.com/{value.lstrip('/')}"

    return value


def extract_video_id(url: str) -> str | None:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path.strip("/")

    if host.endswith("youtu.be") and path:
        return path.split("/")[0]

    if "youtube.com" in host:
        query_video_id = parse_qs(parsed.query).get("v", [None])[0]
        if query_video_id:
            return query_video_id
        parts = path.split("/")
        if len(parts) >= 2 and parts[0] in {"shorts", "embed", "watch"}:
            return parts[1]

    return None


def build_high_quality_thumbnail(video_id: str) -> str:
    return f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg"


def direct_channel_id_from_url(channel_url: str) -> str | None:
    parsed = urlparse(normalize_channel_input(channel_url))
    path = parsed.path.strip("/")
    parts = path.split("/")
    if len(parts) >= 2 and parts[0] == "channel" and parts[1].startswith("UC"):
        return parts[1]
    return None


def request_with_retries(
    url: str,
    session: requests.Session | None = None,
    *,
    proxies: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    context: str = "youtube_fetch",
) -> requests.Response:
    client = session or requests.Session()
    headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0.0.0 Safari/537.36"
        ),
    }
    last_error: Exception | None = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            logger.info("[%s] fetch attempt %s/%s: %s", context, attempt, MAX_RETRIES, url)
            response = client.get(url, headers=headers, timeout=timeout, proxies=proxies)
            logger.info("[%s] response %s for %s", context, response.status_code, url)
            if response.status_code in {403, 429}:
                raise ChannelFetchError("channel_page_blocked", "YouTube blocked the request.", 502)
            response.raise_for_status()
            return response
        except ChannelFetchError:
            raise
        except requests.Timeout as error:
            last_error = error
            logger.warning("[%s] timeout on attempt %s: %s", context, attempt, error)
        except requests.RequestException as error:
            last_error = error
            logger.warning("[%s] request failed on attempt %s: %s", context, attempt, error)

    if isinstance(last_error, requests.Timeout):
        raise ChannelFetchError("upstream_timeout", "YouTube took too long to respond.", 504)

    raise ChannelFetchError("proxy_failed", "Could not reach YouTube through the fetch service.", 502)


def parse_channel_id_from_html(page_html: str) -> str | None:
    html_variants = {
        page_html,
        html.unescape(page_html),
        page_html.replace("\\/", "/").replace("\\u0026", "&"),
        html.unescape(page_html)
        .replace("\\/", "/")
        .replace("\\u0026", "&"),
    }
    patterns = [
        r'"externalId"\s*:\s*"(UC[^"]+)"',
        r'"browseId"\s*:\s*"(UC[^"]+)"',
        r'"channelId"\s*:\s*"(UC[^"]+)"',
        r'<meta\s+itemprop="channelId"\s+content="(UC[^"]+)"',
        r'https://www\.youtube\.com/channel/(UC[0-9A-Za-z_-]+)',
        r'/channel/(UC[0-9A-Za-z_-]+)',
        r'[?&]channel_id=(UC[0-9A-Za-z_-]+)',
        r'feeds/videos\.xml\?channel_id=(UC[0-9A-Za-z_-]+)',
    ]
    for html_variant in html_variants:
        for pattern in patterns:
            match = re.search(pattern, html_variant)
            if match:
                return match.group(1)
    return None


def is_youtube_block_or_consent_page(page_html: str) -> bool:
    lowered = page_html.lower()
    return any(
        marker in lowered
        for marker in [
            "our systems have detected unusual traffic",
            "consent.youtube.com",
            "before you continue to youtube",
            "enable javascript and cookies",
            "sorry, you have been blocked",
        ]
    )


def parse_channel_title_from_html(page_html: str) -> str | None:
    patterns = [
        r'<meta\s+property="og:title"\s+content="([^"]+)"',
        r'"title"\s*:\s*"([^"]+)"',
    ]
    for pattern in patterns:
        match = re.search(pattern, page_html)
        if match:
            return html.unescape(match.group(1))
    return None


def parse_channel_thumbnail_from_html(page_html: str) -> str | None:
    og_image = re.search(r'<meta\s+property="og:image"\s+content="([^"]+)"', page_html)
    if og_image:
        return html.unescape(og_image.group(1))

    avatar = re.search(r'"avatar"\s*:\s*\{"thumbnails"\s*:\s*(\[[^\]]+\])', page_html)
    if not avatar:
        return None

    try:
        thumbnails = json.loads(avatar.group(1))
        if thumbnails:
            return thumbnails[-1].get("url")
    except json.JSONDecodeError:
        return None

    return None


def parse_handle_from_url(channel_url: str) -> str | None:
    parsed = urlparse(normalize_channel_input(channel_url))
    path = unquote(parsed.path.strip("/"))
    if path.startswith("@"):
        return path.split("/")[0]
    return None


def resolve_channel_from_page(
    channel_url: str,
    *,
    session: requests.Session | None = None,
    proxies: dict[str, str] | None = None,
) -> dict[str, Any]:
    normalized_url = normalize_channel_input(channel_url)
    direct_channel_id = direct_channel_id_from_url(normalized_url)

    if direct_channel_id:
        return {
            "channelId": direct_channel_id,
            "title": None,
            "handle": parse_handle_from_url(normalized_url),
            "thumbnailUrl": None,
            "url": f"https://www.youtube.com/channel/{direct_channel_id}",
            "source": "direct_channel_id",
        }

    response = request_with_retries(
        normalized_url,
        session,
        proxies=proxies,
        context="channel_page",
    )
    page_html = response.text
    channel_id = parse_channel_id_from_html(page_html)
    if not channel_id:
        if is_youtube_block_or_consent_page(page_html):
            raise ChannelFetchError(
                "channel_page_blocked",
                "YouTube blocked the channel page request.",
                502,
            )

        page_title = parse_channel_title_from_html(page_html)
        logger.warning(
            "[channel_page] channel id missing; title=%s url=%s html_prefix=%s",
            page_title,
            normalized_url,
            page_html[:300].replace("\n", " ").replace("\r", " "),
        )
        raise ChannelFetchError(
            "channel_id_not_found",
            "We could not find a channel ID on this YouTube page.",
            422,
        )

    return {
        "channelId": channel_id,
        "title": parse_channel_title_from_html(page_html),
        "handle": parse_handle_from_url(normalized_url),
        "thumbnailUrl": parse_channel_thumbnail_from_html(page_html),
        "url": f"https://www.youtube.com/channel/{channel_id}",
        "source": "scrape",
    }


def parse_rss_videos(xml_text: str, limit: int = 12) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    namespaces = {
        "atom": "http://www.w3.org/2005/Atom",
        "yt": "http://www.youtube.com/xml/schemas/2015",
        "media": "http://search.yahoo.com/mrss/",
    }
    root = ElementTree.fromstring(xml_text)

    author = root.find("atom:author", namespaces)
    channel_title = None
    channel_url = None
    if author is not None:
        name = author.find("atom:name", namespaces)
        uri = author.find("atom:uri", namespaces)
        channel_title = name.text if name is not None else None
        channel_url = uri.text if uri is not None else None

    videos: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", namespaces)[:limit]:
        video_id_node = entry.find("yt:videoId", namespaces)
        title_node = entry.find("atom:title", namespaces)
        link_node = entry.find("atom:link", namespaces)
        published_node = entry.find("atom:published", namespaces)
        updated_node = entry.find("atom:updated", namespaces)
        media_group = entry.find("media:group", namespaces)
        description_node = (
            media_group.find("media:description", namespaces)
            if media_group is not None
            else None
        )

        video_id = video_id_node.text if video_id_node is not None else None
        if not video_id:
            link_href = link_node.attrib.get("href") if link_node is not None else None
            video_id = extract_video_id(link_href or "")

        if not video_id:
            continue

        link_href = link_node.attrib.get("href") if link_node is not None else None
        videos.append(
            {
                "videoId": video_id,
                "title": title_node.text if title_node is not None else "",
                "url": link_href or f"https://www.youtube.com/watch?v={video_id}",
                "thumbnailUrl": build_high_quality_thumbnail(video_id),
                "publishedAt": published_node.text if published_node is not None else None,
                "updatedAt": updated_node.text if updated_node is not None else None,
                "description": description_node.text if description_node is not None else None,
            }
        )

    return {"title": channel_title, "url": channel_url}, videos


def fetch_channel_rss(
    channel_id: str,
    *,
    session: requests.Session | None = None,
    proxies: dict[str, str] | None = None,
    limit: int = 12,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={quote(channel_id)}"
    response = request_with_retries(rss_url, session, proxies=proxies, context="channel_rss")
    try:
        return parse_rss_videos(response.text, limit=limit)
    except ElementTree.ParseError as error:
        logger.warning("[channel_rss] parse failed for %s: %s", channel_id, error)
        raise ChannelFetchError("rss_unavailable", "YouTube did not return a readable video feed.", 502)


def build_proxy_config() -> dict[str, str] | None:
    username = os.getenv("PROXY_USERNAME")
    password = os.getenv("PROXY_PASSWORD")
    host = os.getenv("PROXY_HOST", "geo.iproyal.com")
    port = os.getenv("PROXY_PORT", "12321")
    if not username or not password:
        return None
    proxy_url = f"http://{username}:{password}@{host}:{port}"
    return {"http": proxy_url, "https": proxy_url}


def build_channel_preview(
    channel_url: str,
    *,
    session: requests.Session | None = None,
    proxies: dict[str, str] | None = None,
    limit: int = 12,
) -> dict[str, Any]:
    normalized_url = normalize_channel_input(channel_url)
    cache_key = f"channel-preview:{normalized_url}:{limit}"
    cached = cache_get(cache_key)
    if cached:
        logger.info("[channel_preview] cache hit for %s", normalized_url)
        return cached

    channel = resolve_channel_from_page(normalized_url, session=session, proxies=proxies)
    feed_channel, videos = fetch_channel_rss(
        channel["channelId"],
        session=session,
        proxies=proxies,
        limit=limit,
    )

    if feed_channel.get("title") and not channel.get("title"):
        channel["title"] = feed_channel["title"]
    if feed_channel.get("url"):
        channel["url"] = feed_channel["url"]

    response = {
        "ok": True,
        "source": "scrape",
        "channel": channel,
        "videos": videos,
    }
    cache_set(cache_key, response)
    return response

