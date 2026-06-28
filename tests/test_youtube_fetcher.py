import pytest

from youtube_fetcher import (
    ChannelFetchError,
    build_high_quality_thumbnail,
    direct_channel_id_from_url,
    is_youtube_block_or_consent_page,
    map_ytdlp_preview,
    normalize_channel_input,
    normalize_channel_videos_url,
    parse_channel_id_from_html,
    parse_handle_from_url,
    parse_rss_videos,
)


def test_normalize_handle_input():
    assert normalize_channel_input("@repurpuzai") == "https://www.youtube.com/@repurpuzai"


def test_normalize_channel_videos_url_appends_videos_tab():
    assert (
        normalize_channel_videos_url("https://www.youtube.com/@repurpuzai")
        == "https://www.youtube.com/@repurpuzai/videos"
    )
    assert normalize_channel_videos_url("@repurpuzai") == "https://www.youtube.com/@repurpuzai/videos"
    assert (
        normalize_channel_videos_url("https://www.youtube.com/@repurpuzai/videos")
        == "https://www.youtube.com/@repurpuzai/videos"
    )


def test_direct_channel_id_from_url():
    assert (
        direct_channel_id_from_url("https://www.youtube.com/channel/UCabc123")
        == "UCabc123"
    )


def test_parse_handle_from_url():
    assert parse_handle_from_url("https://www.youtube.com/@repurpuzai/videos") == "@repurpuzai"


def test_parse_channel_id_from_html_external_id():
    page_html = '{"externalId":"UC_x5XG1OV2P6uZZ5FSM9Ttw","title":"Google"}'
    assert parse_channel_id_from_html(page_html) == "UC_x5XG1OV2P6uZZ5FSM9Ttw"


def test_parse_channel_id_from_html_meta():
    page_html = '<meta itemprop="channelId" content="UC123456789">'
    assert parse_channel_id_from_html(page_html) == "UC123456789"


def test_parse_channel_id_from_escaped_channel_url():
    page_html = (
        r'{"url":"https:\/\/www.youtube.com\/channel\/UC_x5XG1OV2P6uZZ5FSM9Ttw"}'
    )
    assert parse_channel_id_from_html(page_html) == "UC_x5XG1OV2P6uZZ5FSM9Ttw"


def test_parse_channel_id_from_escaped_feed_url():
    page_html = (
        r'{"url":"\/feeds\/videos.xml?channel_id=UC_x5XG1OV2P6uZZ5FSM9Ttw"}'
    )
    assert parse_channel_id_from_html(page_html) == "UC_x5XG1OV2P6uZZ5FSM9Ttw"


def test_detects_youtube_block_page():
    assert is_youtube_block_or_consent_page(
        "Before you continue to YouTube, enable JavaScript and cookies"
    )


def test_parse_rss_videos_uses_maxres_thumbnail():
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns:yt="http://www.youtube.com/xml/schemas/2015"
          xmlns:media="http://search.yahoo.com/mrss/"
          xmlns="http://www.w3.org/2005/Atom">
      <author>
        <name>Repurpuz</name>
        <uri>https://www.youtube.com/channel/UCabc123</uri>
      </author>
      <entry>
        <yt:videoId>abc123XYZ</yt:videoId>
        <title>Video title</title>
        <link rel="alternate" href="https://www.youtube.com/watch?v=abc123XYZ"/>
        <published>2026-06-15T00:00:00+00:00</published>
        <updated>2026-06-15T01:00:00+00:00</updated>
        <media:group>
          <media:description>Video description</media:description>
        </media:group>
      </entry>
    </feed>
    """

    channel, videos = parse_rss_videos(xml)

    assert channel["title"] == "Repurpuz"
    assert channel["url"] == "https://www.youtube.com/channel/UCabc123"
    assert videos == [
        {
            "videoId": "abc123XYZ",
            "title": "Video title",
            "url": "https://www.youtube.com/watch?v=abc123XYZ",
            "thumbnailUrl": build_high_quality_thumbnail("abc123XYZ"),
            "publishedAt": "2026-06-15T00:00:00+00:00",
            "updatedAt": "2026-06-15T01:00:00+00:00",
            "description": "Video description",
        }
    ]


def test_map_ytdlp_preview_returns_channel_and_high_quality_video_thumbnails():
    info = {
        "id": "UCabc123",
        "channel_id": "UCabc123",
        "channel": "Repurpuz",
        "title": "Repurpuz - Videos",
        "webpage_url": "https://www.youtube.com/@repurpuzai/videos",
        "thumbnails": [
            {"url": "https://yt3.ggpht.com/small"},
            {"url": "https://yt3.ggpht.com/large"},
        ],
        "entries": [
            {
                "id": "video123",
                "title": "Video title",
                "url": "https://www.youtube.com/watch?v=video123",
                "duration": 123,
                "upload_date": "20260615",
                "description": "Video description",
                "thumbnails": [{"url": "https://i.ytimg.com/vi/video123/hqdefault.jpg"}],
            }
        ],
    }

    preview = map_ytdlp_preview(info, "https://www.youtube.com/@repurpuzai/videos")

    assert preview["source"] == "yt_dlp"
    assert preview["channel"] == {
        "channelId": "UCabc123",
        "title": "Repurpuz",
        "handle": "@repurpuzai",
        "thumbnailUrl": "https://yt3.ggpht.com/large",
        "url": "https://www.youtube.com/channel/UCabc123",
        "source": "yt_dlp",
    }
    assert preview["videos"] == [
        {
            "videoId": "video123",
            "title": "Video title",
            "url": "https://www.youtube.com/watch?v=video123",
            "thumbnailUrl": build_high_quality_thumbnail("video123"),
            "publishedAt": "2026-06-15T00:00:00+00:00",
            "updatedAt": None,
            "description": "Video description",
            "durationSeconds": 123,
        }
    ]


def test_invalid_channel_input_has_product_code():
    with pytest.raises(ChannelFetchError) as error:
        normalize_channel_input(" ")

    assert error.value.code == "invalid_channel_url"
