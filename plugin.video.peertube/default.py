# -*- coding: utf-8 -*-
# PeerTube addon for Kodi
# Copyright (C) ANGAD Software
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlparse
from urllib.request import Request, urlopen

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo("id")
ADDON_PATH = ADDON.getAddonInfo("path")
HANDLE = int(sys.argv[1])
PLUGIN_URL = sys.argv[0]
SEPIA = "https://sepiasearch.org"
UA = "Kodi-PeerTube/1.0 (ANGAD Software)"
QUALITY_MAP = {0: 0, 1: 1080, 2: 720, 3: 480, 4: 360}  # 5 = ask


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def S(string_id):
    return ADDON.getLocalizedString(string_id)


def log(msg):
    xbmc.log("[%s] %s" % (ADDON_ID, msg), xbmc.LOGINFO)


def notify(msg):
    xbmcgui.Dialog().notification("PeerTube", msg, xbmcgui.NOTIFICATION_ERROR, 4000)


def build_url(**kwargs):
    return PLUGIN_URL + "?" + urlencode({k: v for k, v in kwargs.items() if v is not None})


def instance():
    url = (ADDON.getSetting("instance") or "https://framatube.org").strip().rstrip("/")
    if not url.startswith("http"):
        url = "https://" + url
    return url


def per_page():
    try:
        return max(10, min(100, int(ADDON.getSetting("per_page") or 25)))
    except ValueError:
        return 25


def nsfw_value():
    return "true" if ADDON.getSetting("nsfw") == "true" else "false"


def api_get(base, path, params=None):
    url = base.rstrip("/") + "/api/v1/" + path.lstrip("/")
    if params:
        url += "?" + urlencode(params)
    log("GET " + url)
    req = Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (HTTPError, URLError, ValueError, OSError) as exc:
        log("API error: %s" % exc)
        notify(S(30011))
        return None


def base_of(video, fallback):
    """Videos can live on other instances (e.g. SepiaSearch results)."""
    url = video.get("url") or ""
    parsed = urlparse(url)
    if parsed.scheme and parsed.netloc:
        return "%s://%s" % (parsed.scheme, parsed.netloc)
    return fallback


def abs_url(base, value):
    if not value:
        return ""
    if value.startswith("http"):
        return value
    return base + value


def set_info(item, video, base):
    title = video.get("name", "")
    channel = (video.get("channel") or {}).get("displayName", "")
    account = (video.get("account") or {}).get("displayName", "")
    views = video.get("views")
    plot_parts = []
    if channel:
        plot_parts.append(channel)
    elif account:
        plot_parts.append(account)
    if views is not None:
        plot_parts.append("%s views" % views)
    if video.get("isLive"):
        plot_parts.append("LIVE")
    plot = "\n".join(plot_parts)
    published = (video.get("publishedAt") or "")[:10]
    duration = int(video.get("duration") or 0)

    tag = item.getVideoInfoTag()
    if hasattr(tag, "setTitle"):  # Kodi 20+
        tag.setTitle(title)
        tag.setPlot(plot)
        tag.setDuration(duration)
        if published:
            tag.setPremiered(published)
        tag.setMediaType("video")
    else:  # Kodi 19
        info = {"title": title, "plot": plot, "duration": duration, "mediatype": "video"}
        if published:
            info["premiered"] = published
        item.setInfo("video", info)


def add_dir(label, url, art=None):
    item = xbmcgui.ListItem(label=label)
    item.setArt(art or {"icon": ADDON_PATH + "/icon.png", "fanart": ADDON_PATH + "/fanart.jpg"})
    xbmcplugin.addDirectoryItem(HANDLE, url, item, True)


# --------------------------------------------------------------------------
# views
# --------------------------------------------------------------------------
def root():
    entries = [
        (30000, build_url(action="list", kind="trending")),
        (30001, build_url(action="list", kind="recent")),
        (30002, build_url(action="list", kind="popular")),
        (30003, build_url(action="list", kind="local")),
        (30004, build_url(action="list", kind="live")),
        (30005, build_url(action="categories")),
        (30006, build_url(action="search")),
    ]
    for sid, url in entries:
        add_dir(S(sid), url)
    xbmcplugin.endOfDirectory(HANDLE)


def render_videos(base, data, count, start, next_args):
    xbmcplugin.setContent(HANDLE, "videos")
    videos = (data or {}).get("data", [])
    total = (data or {}).get("total", 0)
    if not videos:
        xbmcgui.Dialog().notification("PeerTube", S(30012), xbmcgui.NOTIFICATION_INFO, 3000)
    for v in videos:
        vbase = base_of(v, base)
        item = xbmcgui.ListItem(label=v.get("name", "?"))
        set_info(item, v, vbase)
        thumb = v.get("thumbnailUrl") or abs_url(vbase, v.get("thumbnailPath"))
        poster = v.get("previewUrl") or abs_url(vbase, v.get("previewPath")) or thumb
        item.setArt({"thumb": thumb, "icon": thumb, "poster": poster, "fanart": poster})
        item.setProperty("IsPlayable", "true")
        channel = v.get("channel") or {}
        if channel.get("name"):
            chan_host = channel.get("host")
            chan_name = channel["name"] + ("@" + chan_host if chan_host else "")
            chan_url = build_url(action="channel", base=vbase, name=chan_name)
            item.addContextMenuItems([(S(30008), "Container.Update(%s)" % chan_url)])
        url = build_url(action="play", base=vbase, uuid=v.get("uuid") or v.get("shortUUID"))
        xbmcplugin.addDirectoryItem(HANDLE, url, item, False)
    if start + count < total:
        args = dict(next_args)
        args["start"] = start + count
        add_dir("%s >>" % S(30007), build_url(**args))
    xbmcplugin.endOfDirectory(HANDLE)


def list_videos(kind, start):
    base = instance()
    count = per_page()
    params = {"start": start, "count": count, "nsfw": nsfw_value()}
    if kind == "trending":
        params["sort"] = "-trending"
    elif kind == "recent":
        params["sort"] = "-publishedAt"
    elif kind == "popular":
        params["sort"] = "-views"
    elif kind == "local":
        params["sort"] = "-publishedAt"
        params["filter"] = "local"
    elif kind == "live":
        params["sort"] = "-publishedAt"
        params["isLive"] = "true"
    data = api_get(base, "videos", params)
    render_videos(base, data, count, start, {"action": "list", "kind": kind})


def categories():
    base = instance()
    data = api_get(base, "videos/categories")
    if data:
        for cid, name in sorted(data.items(), key=lambda kv: int(kv[0])):
            add_dir(name, build_url(action="category", id=cid))
    xbmcplugin.endOfDirectory(HANDLE)


def list_category(cid, start):
    base = instance()
    count = per_page()
    params = {"start": start, "count": count, "sort": "-publishedAt",
              "categoryOneOf": cid, "nsfw": nsfw_value()}
    data = api_get(base, "videos", params)
    render_videos(base, data, count, start, {"action": "category", "id": cid})


def search(query, start):
    if not query:
        kb = xbmc.Keyboard("", S(30013))
        kb.doModal()
        if not kb.isConfirmed() or not kb.getText().strip():
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
            return
        query = kb.getText().strip()
    count = per_page()
    params = {"search": query, "start": start, "count": count, "nsfw": nsfw_value()}
    base = SEPIA if ADDON.getSetting("use_sepia") == "true" else instance()
    data = api_get(base, "search/videos", params)
    render_videos(base if base != SEPIA else instance(), data, count, start,
                  {"action": "search", "q": query})


def channel(base, name, start):
    count = per_page()
    params = {"start": start, "count": count, "sort": "-publishedAt", "nsfw": nsfw_value()}
    data = api_get(base, "video-channels/%s/videos" % name, params)
    render_videos(base, data, count, start, {"action": "channel", "base": base, "name": name})


def play(base, uuid):
    video = api_get(base, "videos/%s" % uuid)
    if not video:
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return

    streams = []  # (resolution, label, url)
    hls_url = None
    for f in video.get("files") or []:
        if f.get("fileUrl"):
            res = (f.get("resolution") or {}).get("id", 0)
            streams.append((res, "%sp" % res if res else "?", f["fileUrl"]))
    for pl in video.get("streamingPlaylists") or []:
        if pl.get("playlistUrl") and not hls_url:
            hls_url = pl["playlistUrl"]
        if not streams:
            for f in pl.get("files") or []:
                if f.get("fileUrl"):
                    res = (f.get("resolution") or {}).get("id", 0)
                    streams.append((res, "%sp" % res if res else "?", f["fileUrl"]))

    chosen = None
    if streams:
        streams.sort(key=lambda s: s[0], reverse=True)
        try:
            q = int(ADDON.getSetting("quality") or 0)
        except ValueError:
            q = 0
        if q == 5 and len(streams) > 1:
            idx = xbmcgui.Dialog().select(S(30009), [s[1] for s in streams])
            if idx < 0:
                xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
                return
            chosen = streams[idx][2]
        else:
            limit = QUALITY_MAP.get(q, 0)
            if limit:
                fitting = [s for s in streams if s[0] <= limit]
                chosen = (fitting[0] if fitting else streams[-1])[2]
            else:
                chosen = streams[0][2]
    elif hls_url:
        chosen = hls_url

    if not chosen:
        notify(S(30010))
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return

    item = xbmcgui.ListItem(path=chosen)
    thumb = abs_url(base, video.get("previewPath") or video.get("thumbnailPath"))
    if thumb:
        item.setArt({"thumb": thumb})
    item.setInfo("video", {"title": video.get("name", ""), "plot": video.get("description") or ""})
    xbmcplugin.setResolvedUrl(HANDLE, True, item)


# --------------------------------------------------------------------------
# router
# --------------------------------------------------------------------------
def router(params):
    action = params.get("action")
    start = int(params.get("start", 0))
    if action is None:
        root()
    elif action == "list":
        list_videos(params.get("kind", "trending"), start)
    elif action == "categories":
        categories()
    elif action == "category":
        list_category(params["id"], start)
    elif action == "search":
        search(params.get("q"), start)
    elif action == "channel":
        channel(params["base"], params["name"], start)
    elif action == "play":
        play(params["base"], params["uuid"])


if __name__ == "__main__":
    router(dict(parse_qsl(sys.argv[2][1:])))
