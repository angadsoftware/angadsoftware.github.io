# -*- coding: utf-8 -*-
"""Apple Podcasts client for Kodi (Kodi 19+ / Python 3).

Discovery uses Apple's public iTunes Search API and Marketing Tools top charts.
Episodes are read from each podcast's public RSS feed and streamed directly.
"""
import json
import re
import sys
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode, parse_qsl, quote_plus
from urllib.request import Request, urlopen

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo("id")
HANDLE = int(sys.argv[1])
BASE_URL = sys.argv[0]
UA = "Kodi-ApplePodcasts/1.0"
ITUNES_NS = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"


# ---------- helpers ----------
def S(sid):
    return ADDON.getLocalizedString(sid)


def build_url(**kwargs):
    return "{}?{}".format(BASE_URL, urlencode(kwargs))


def http_get(url, timeout=20):
    req = Request(url, headers={"User-Agent": UA})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read()


def get_json(url):
    return json.loads(http_get(url).decode("utf-8"))


def notify(msg):
    xbmcgui.Dialog().notification("Apple Podcasts", msg, xbmcgui.NOTIFICATION_ERROR, 4000)


def country():
    c = (ADDON.getSetting("country") or "au").strip().lower()
    return c if len(c) == 2 else "au"


def episode_limit():
    try:
        return max(1, int(ADDON.getSetting("episode_limit") or 100))
    except ValueError:
        return 100


def big_art(url):
    return re.sub(r"\d+x\d+(bb)?\.", "600x600bb.", url) if url else ""


def strip_html(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", text).strip()


def parse_duration(value):
    if not value:
        return 0
    value = value.strip()
    try:
        parts = [int(float(p)) for p in value.split(":")]
    except ValueError:
        return 0
    secs = 0
    for p in parts:
        secs = secs * 60 + p
    return secs


# ---------- subscriptions ----------
def subs_path():
    folder = xbmcvfs.translatePath(ADDON.getAddonInfo("profile"))
    if not xbmcvfs.exists(folder):
        xbmcvfs.mkdirs(folder)
    return folder + "subscriptions.json"


def load_subs():
    try:
        with open(subs_path(), "r", encoding="utf-8") as f:
            return json.load(f)
    except (IOError, OSError, ValueError):
        return {}


def save_subs(subs):
    with open(subs_path(), "w", encoding="utf-8") as f:
        json.dump(subs, f)


# ---------- list builders ----------
def add_podcast_item(pid, name, artist, art):
    li = xbmcgui.ListItem(label=name)
    li.setArt({"thumb": art, "icon": art, "poster": art})
    set_music_info(li, {"title": name, "artist": artist, "comment": artist})
    subs = load_subs()
    if str(pid) in subs:
        cm = [(S(30014), "RunPlugin({})".format(build_url(action="unsubscribe", id=pid)))]
    else:
        cm = [(S(30013), "RunPlugin({})".format(
            build_url(action="subscribe", id=pid, name=name, art=art)))]
    li.addContextMenuItems(cm)
    xbmcplugin.addDirectoryItem(HANDLE, build_url(action="podcast", id=pid, art=art), li, True)


def set_music_info(li, info):
    """Use the modern info tag where available (Kodi 20+), else setInfo."""
    if hasattr(li, "getMusicInfoTag"):
        try:
            tag = li.getMusicInfoTag()
            tag.setTitle(info.get("title", ""))
            if info.get("artist"):
                tag.setArtist(info["artist"])
            if info.get("comment"):
                tag.setComment(info["comment"])
            if info.get("duration"):
                tag.setDuration(int(info["duration"]))
            if info.get("date"):
                tag.setReleaseDate(info["date"])
            tag.setMediaType("song")
            return
        except Exception:
            pass
    li.setInfo("music", info)


def root_menu():
    items = [
        (S(30010), build_url(action="top")),
        (S(30011), build_url(action="search")),
        (S(30012), build_url(action="subscriptions")),
    ]
    icon = ADDON.getAddonInfo("icon")
    for label, url in items:
        li = xbmcgui.ListItem(label=label)
        li.setArt({"icon": icon, "thumb": icon})
        xbmcplugin.addDirectoryItem(HANDLE, url, li, True)
    xbmcplugin.endOfDirectory(HANDLE)


def list_top():
    url = "https://rss.applemarketingtools.com/api/v2/{}/podcasts/top/50/podcasts.json".format(country())
    try:
        results = get_json(url)["feed"]["results"]
    except Exception as e:
        xbmc.log("[ApplePodcasts] top charts failed: {}".format(e), xbmc.LOGERROR)
        notify(S(30016))
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        return
    xbmcplugin.setContent(HANDLE, "albums")
    for r in results:
        add_podcast_item(r.get("id"), r.get("name", ""), r.get("artistName", ""),
                         big_art(r.get("artworkUrl100", "")))
    xbmcplugin.endOfDirectory(HANDLE)


def list_search(query=None):
    if not query:
        query = xbmcgui.Dialog().input(S(30011), type=xbmcgui.INPUT_ALPHANUM)
        if not query:
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
            return
    url = ("https://itunes.apple.com/search?media=podcast&entity=podcast&limit=50"
           "&country={}&term={}".format(country(), quote_plus(query)))
    try:
        results = get_json(url).get("results", [])
    except Exception as e:
        xbmc.log("[ApplePodcasts] search failed: {}".format(e), xbmc.LOGERROR)
        notify(S(30016))
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        return
    if not results:
        xbmcgui.Dialog().notification("Apple Podcasts", S(30015), xbmcgui.NOTIFICATION_INFO, 3000)
    xbmcplugin.setContent(HANDLE, "albums")
    for r in results:
        add_podcast_item(r.get("collectionId"), r.get("collectionName", ""),
                         r.get("artistName", ""), r.get("artworkUrl600", ""))
    xbmcplugin.endOfDirectory(HANDLE)


def list_subscriptions():
    subs = load_subs()
    xbmcplugin.setContent(HANDLE, "albums")
    for pid, data in sorted(subs.items(), key=lambda kv: kv[1].get("name", "").lower()):
        add_podcast_item(pid, data.get("name", ""), "", data.get("art", ""))
    xbmcplugin.endOfDirectory(HANDLE)


def list_episodes(pid, fallback_art=""):
    try:
        data = get_json("https://itunes.apple.com/lookup?id={}&country={}".format(pid, country()))
        feed_url = data["results"][0]["feedUrl"]
        root = ET.fromstring(http_get(feed_url, timeout=30))
    except Exception as e:
        xbmc.log("[ApplePodcasts] feed failed: {}".format(e), xbmc.LOGERROR)
        notify(S(30016))
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        return

    channel = root.find("channel")
    if channel is None:
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        return
    show_title = channel.findtext("title", "")
    img = channel.find(ITUNES_NS + "image")
    show_art = (img.get("href") if img is not None else "") or fallback_art

    xbmcplugin.setContent(HANDLE, "songs")
    for item in channel.findall("item")[:episode_limit()]:
        enc = item.find("enclosure")
        if enc is None or not enc.get("url"):
            continue
        title = item.findtext("title", "Untitled")
        desc = strip_html(item.findtext(ITUNES_NS + "summary")
                          or item.findtext("description") or "")
        duration = parse_duration(item.findtext(ITUNES_NS + "duration"))
        date_str = ""
        try:
            date_str = parsedate_to_datetime(item.findtext("pubDate", "")).strftime("%Y-%m-%d")
        except Exception:
            pass
        ep_img = item.find(ITUNES_NS + "image")
        art = (ep_img.get("href") if ep_img is not None else "") or show_art

        li = xbmcgui.ListItem(label=title)
        li.setArt({"thumb": art, "icon": art, "poster": art})
        li.setProperty("IsPlayable", "true")
        comment = "{}\n\n{}".format(date_str, desc) if date_str else desc
        set_music_info(li, {"title": title, "artist": show_title, "comment": comment,
                            "duration": duration, "date": date_str})
        xbmcplugin.addDirectoryItem(HANDLE, enc.get("url"), li, False)
    xbmcplugin.endOfDirectory(HANDLE)


# ---------- router ----------
def router(params):
    action = params.get("action")
    if action is None:
        root_menu()
    elif action == "top":
        list_top()
    elif action == "search":
        list_search(params.get("query"))
    elif action == "subscriptions":
        list_subscriptions()
    elif action == "podcast":
        list_episodes(params["id"], params.get("art", ""))
    elif action == "subscribe":
        subs = load_subs()
        subs[params["id"]] = {"name": params.get("name", ""), "art": params.get("art", "")}
        save_subs(subs)
        xbmcgui.Dialog().notification("Apple Podcasts", params.get("name", ""),
                                      xbmcgui.NOTIFICATION_INFO, 2000)
    elif action == "unsubscribe":
        subs = load_subs()
        subs.pop(params["id"], None)
        save_subs(subs)
        xbmc.executebuiltin("Container.Refresh")


if __name__ == "__main__":
    router(dict(parse_qsl(sys.argv[2][1:])))
