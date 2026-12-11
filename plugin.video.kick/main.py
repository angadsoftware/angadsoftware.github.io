# -*- coding: utf-8 -*-
"""Kick.com add-on for Kodi 19+ (unofficial)."""
import sys
import json
import urllib.request
import urllib.parse
import urllib.error

import xbmc
import xbmcgui
import xbmcplugin
import xbmcaddon
import xbmcvfs

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo('id')
HANDLE = int(sys.argv[1])
BASE_URL = sys.argv[0]
PROFILE = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
FAV_FILE = PROFILE + 'favorites.json'

SITE = 'https://kick.com'
# Unofficial endpoints - Kick may change these without notice.
EP_CHANNEL = SITE + '/api/v2/channels/{slug}'
EP_VIDEOS = SITE + '/api/v2/channels/{slug}/videos'
EP_CLIPS = SITE + '/api/v2/channels/{slug}/clips?cursor=0&sort=view&time=all'
EP_VIDEO = SITE + '/api/v1/video/{uuid}'
# Several candidates are tried in order; Kick changes these from time to time.
EP_LIVE = [
    SITE + '/stream/livestreams/en?page={page}&limit={limit}',
    SITE + '/api/v1/livestreams?page={page}&limit={limit}&sort=viewer_count',
    SITE + '/stream/featured-livestreams/en',
]
EP_LIVE_CAT = [
    SITE + '/stream/livestreams/en?page={page}&limit={limit}&subcategory={cat}',
    SITE + '/api/v1/livestreams?page={page}&limit={limit}&subcategory={cat}&sort=viewer_count',
]
EP_CATEGORIES = [
    SITE + '/api/v1/subcategories?limit={limit}&page={page}',
    SITE + '/api/v1/categories?limit={limit}&page={page}',
    SITE + '/api/v1/categories/top',
]


# ---------------------------------------------------------------- helpers
def log(msg):
    xbmc.log('[%s] %s' % (ADDON_ID, msg), xbmc.LOGINFO)


def notify(msg, icon=xbmcgui.NOTIFICATION_INFO):
    xbmcgui.Dialog().notification('Kick', msg, icon, 5000)


def build_url(**params):
    return BASE_URL + '?' + urllib.parse.urlencode(params)


def get_json(url, quiet=False):
    headers = {
        'User-Agent': ADDON.getSetting('user_agent') or 'Mozilla/5.0',
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'en-US,en;q=0.9',
        'Referer': SITE + '/',
    }
    cookie = ADDON.getSetting('cookie').strip()
    if cookie:
        headers['Cookie'] = cookie
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        log('HTTP %s for %s' % (e.code, url))
        if quiet:
            return None
        if e.code in (403, 429):
            notify('Blocked by Kick/Cloudflare (HTTP %s). Try setting a cookie in add-on settings.' % e.code,
                   xbmcgui.NOTIFICATION_ERROR)
        elif e.code == 404:
            notify('Not found', xbmcgui.NOTIFICATION_WARNING)
        else:
            notify('HTTP error %s' % e.code, xbmcgui.NOTIFICATION_ERROR)
    except Exception as e:  # noqa
        log('Request failed: %s' % e)
        if not quiet:
            notify('Request failed: %s' % e, xbmcgui.NOTIFICATION_ERROR)
    return None


def first_list(urls):
    """Try each URL quietly; return the first non-empty list of items."""
    for u in urls:
        items = extract_list(get_json(u, quiet=True))
        if items:
            log('Using endpoint %s' % u)
            return items
    return []


def page_size():
    try:
        return int(ADDON.getSetting('page_size') or 32)
    except ValueError:
        return 32


def pick(d, *keys):
    """Safe nested getter: pick(d, 'a', 'b') -> d['a']['b'] or None."""
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def thumb_of(obj):
    t = obj.get('thumbnail') if isinstance(obj, dict) else None
    if isinstance(t, dict):
        return t.get('src') or t.get('url') or t.get('srcset', '').split(' ')[0]
    if isinstance(t, str):
        return t
    return ''


def load_favs():
    try:
        if xbmcvfs.exists(FAV_FILE):
            with xbmcvfs.File(FAV_FILE) as f:
                return json.loads(f.read() or '[]')
    except Exception as e:  # noqa
        log('fav load failed: %s' % e)
    return []


def save_favs(favs):
    if not xbmcvfs.exists(PROFILE):
        xbmcvfs.mkdirs(PROFILE)
    with xbmcvfs.File(FAV_FILE, 'w') as f:
        f.write(json.dumps(sorted(set(favs))))


def add_dir(label, url, art=None, info=None, ctx=None, folder=True):
    li = xbmcgui.ListItem(label=label)
    if art:
        li.setArt(art)
    if info:
        li.setInfo('video', info)
    if ctx:
        li.addContextMenuItems(ctx)
    xbmcplugin.addDirectoryItem(HANDLE, url, li, folder)
    return li


def fav_ctx(slug):
    favs = load_favs()
    if slug in favs:
        return [('Remove from favourites', 'RunPlugin(%s)' % build_url(mode='fav_remove', slug=slug))]
    return [('Add to favourites', 'RunPlugin(%s)' % build_url(mode='fav_add', slug=slug))]


# ---------------------------------------------------------------- views
def root():
    add_dir('Live streams', build_url(mode='live', page=1), {'icon': 'DefaultTVShows.png'})
    add_dir('Categories', build_url(mode='categories', page=1), {'icon': 'DefaultGenre.png'})
    add_dir('Favourite channels', build_url(mode='favorites'), {'icon': 'DefaultMusicTop100.png'})
    add_dir('Open channel by name…', build_url(mode='search'), {'icon': 'DefaultAddonsSearch.png'})
    xbmcplugin.endOfDirectory(HANDLE)


def list_streams(items, next_params=None):
    xbmcplugin.setContent(HANDLE, 'videos')
    for it in items:
        # NB: top-level 'slug' may be a per-livestream slug; the channel slug lives in channel.slug
        slug = pick(it, 'channel', 'slug') or it.get('slug')
        if not slug:
            continue
        name = pick(it, 'channel', 'user', 'username') or pick(it, 'channel', 'name') or slug
        title = it.get('session_title') or it.get('stream_title') or ''
        viewers = it.get('viewer_count', it.get('viewers', 0))
        cat = ''
        cats = it.get('categories')
        if isinstance(cats, list) and cats:
            cat = cats[0].get('name', '')
        elif isinstance(it.get('category'), dict):
            cat = it['category'].get('name', '')
        label = '[B]%s[/B] - %s' % (name, title) if title else name
        if viewers:
            label += '  [COLOR gray](%s viewers)[/COLOR]' % viewers
        li = xbmcgui.ListItem(label=label)
        art = thumb_of(it)
        if art:
            li.setArt({'thumb': art, 'icon': art, 'fanart': art})
        li.setInfo('video', {'title': title or name, 'plot': '%s\n%s' % (cat, title), 'genre': cat})
        li.setProperty('IsPlayable', 'true')
        li.addContextMenuItems(fav_ctx(slug) + [
            ('Past broadcasts', 'Container.Update(%s)' % build_url(mode='vods', slug=slug)),
            ('Clips', 'Container.Update(%s)' % build_url(mode='clips', slug=slug)),
        ])
        xbmcplugin.addDirectoryItem(HANDLE, build_url(mode='play_live', slug=slug), li, False)
    if next_params:
        add_dir('Next page >>', build_url(**next_params))
    xbmcplugin.endOfDirectory(HANDLE)


def extract_list(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ('data', 'livestreams', 'items'):
            if isinstance(data.get(k), list):
                return data[k]
    return []


def live(page, cat=None):
    limit = page_size()
    if cat:
        urls = [u.format(page=page, limit=limit, cat=urllib.parse.quote(cat)) for u in EP_LIVE_CAT]
    else:
        urls = [u.format(page=page, limit=limit) for u in EP_LIVE]
    items = first_list(urls)
    if not items:
        notify('Could not load streams (Kick API changed or blocked). See kodi.log.', xbmcgui.NOTIFICATION_WARNING)
    nxt = None
    if len(items) >= limit:
        nxt = {'mode': 'live', 'page': page + 1}
        if cat:
            nxt['cat'] = cat
    list_streams(items, nxt)


def categories(page):
    limit = page_size()
    items = first_list([u.format(limit=limit, page=page) for u in EP_CATEGORIES])
    if not items:
        notify('Could not load categories. See kodi.log.', xbmcgui.NOTIFICATION_WARNING)
    xbmcplugin.setContent(HANDLE, 'genres')
    for c in items:
        slug = c.get('slug')
        if not slug:
            continue
        art = pick(c, 'banner', 'src') or pick(c, 'banner', 'url') or ''
        li = add_dir(c.get('name', slug), build_url(mode='live', page=1, cat=slug),
                     {'thumb': art, 'icon': art, 'poster': art} if art else None)
    if len(items) >= limit:
        add_dir('Next page >>', build_url(mode='categories', page=page + 1))
    xbmcplugin.endOfDirectory(HANDLE)


def favorites():
    favs = load_favs()
    if not favs:
        notify('No favourites yet. Use the context menu on a stream or channel.')
    for slug in favs:
        add_dir(slug, build_url(mode='channel', slug=slug), {'icon': 'DefaultActor.png'}, ctx=fav_ctx(slug))
    xbmcplugin.endOfDirectory(HANDLE)


def search():
    kb = xbmc.Keyboard('', 'Channel name (as in kick.com/<name>)')
    kb.doModal()
    if kb.isConfirmed() and kb.getText().strip():
        slug = kb.getText().strip().lower().replace(' ', '_')
        channel(slug)
    else:
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)


def channel(slug):
    data = get_json(EP_CHANNEL.format(slug=slug))
    if not data:
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        return
    name = pick(data, 'user', 'username') or slug
    avatar = pick(data, 'user', 'profile_pic') or ''
    ls = data.get('livestream')
    ctx = fav_ctx(slug)
    if ls:
        title = ls.get('session_title') or 'Live'
        li = xbmcgui.ListItem(label='[COLOR red]● LIVE[/COLOR] %s - %s' % (name, title))
        art = thumb_of(ls) or avatar
        li.setArt({'thumb': art, 'icon': art, 'fanart': art})
        li.setInfo('video', {'title': title, 'plot': pick(data, 'user', 'bio') or ''})
        li.setProperty('IsPlayable', 'true')
        li.addContextMenuItems(ctx)
        xbmcplugin.addDirectoryItem(HANDLE, build_url(mode='play_live', slug=slug), li, False)
    else:
        add_dir('%s is offline' % name, build_url(mode='channel', slug=slug),
                {'icon': avatar, 'thumb': avatar}, ctx=ctx, folder=False)
    add_dir('Past broadcasts', build_url(mode='vods', slug=slug), {'icon': 'DefaultVideo.png', 'thumb': avatar}, ctx=ctx)
    add_dir('Clips', build_url(mode='clips', slug=slug), {'icon': 'DefaultVideo.png', 'thumb': avatar}, ctx=ctx)
    xbmcplugin.endOfDirectory(HANDLE)


def vods(slug):
    items = extract_list(get_json(EP_VIDEOS.format(slug=slug)))
    xbmcplugin.setContent(HANDLE, 'videos')
    for it in items:
        v = it.get('video') or {}
        uuid = v.get('uuid') or it.get('uuid')
        if not uuid:
            continue
        title = it.get('session_title') or v.get('title') or uuid
        dur = it.get('duration') or 0
        try:
            dur = int(dur) // 1000 if int(dur) > 100000 else int(dur)  # ms vs s
        except (TypeError, ValueError):
            dur = 0
        art = thumb_of(it)
        li = xbmcgui.ListItem(label=title)
        if art:
            li.setArt({'thumb': art, 'icon': art, 'fanart': art})
        li.setInfo('video', {'title': title, 'duration': dur, 'aired': (it.get('start_time') or it.get('created_at') or '')[:10],
                             'plot': 'Views: %s' % (v.get('views') or it.get('views') or 0)})
        li.setProperty('IsPlayable', 'true')
        src = it.get('source') or v.get('source') or it.get('playback_url') or v.get('playback_url')
        if src:
            target = build_url(mode='play_url', url=src)
        else:
            log('VOD item has no source, keys: %s / video keys: %s' % (list(it.keys()), list(v.keys())))
            target = build_url(mode='play_vod', uuid=uuid, slug=slug)
        xbmcplugin.addDirectoryItem(HANDLE, target, li, False)
    xbmcplugin.endOfDirectory(HANDLE)


def clips(slug):
    data = get_json(EP_CLIPS.format(slug=slug))
    items = extract_list(data.get('clips') if isinstance(data, dict) and 'clips' in data else data)
    xbmcplugin.setContent(HANDLE, 'videos')
    for it in items:
        url = it.get('video_url') or it.get('clip_url')
        if not url:
            continue
        title = it.get('title') or 'Clip'
        art = it.get('thumbnail_url') or thumb_of(it)
        li = xbmcgui.ListItem(label=title)
        if art:
            li.setArt({'thumb': art, 'icon': art})
        li.setInfo('video', {'title': title, 'duration': it.get('duration') or 0,
                             'plot': 'Views: %s' % (it.get('views') or it.get('view_count') or 0)})
        li.setProperty('IsPlayable', 'true')
        xbmcplugin.addDirectoryItem(HANDLE, build_url(mode='play_url', url=url), li, False)
    xbmcplugin.endOfDirectory(HANDLE)


# ---------------------------------------------------------------- playback
def resolve(url):
    li = xbmcgui.ListItem(path=url)
    if '.m3u8' in url:
        li.setMimeType('application/x-mpegURL')
        li.setContentLookup(False)
        if ADDON.getSettingBool('use_ia'):
            li.setProperty('inputstream', 'inputstream.adaptive')
            li.setProperty('inputstream.adaptive.manifest_type', 'hls')
    xbmcplugin.setResolvedUrl(HANDLE, True, li)


def fail():
    xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())


def play_live(slug):
    data = get_json(EP_CHANNEL.format(slug=slug))
    url = data.get('playback_url') if data else None
    if not url or not data.get('livestream'):
        notify('%s is offline' % slug, xbmcgui.NOTIFICATION_WARNING)
        return fail()
    resolve(url)


def play_vod(uuid, slug=None):
    cands = [SITE + '/api/v1/video/' + uuid, SITE + '/api/v2/video/' + uuid]
    for u in cands:
        data = get_json(u, quiet=True)
        if isinstance(data, dict):
            url = data.get('source') or data.get('playback_url') or pick(data, 'video', 'source')
            if url:
                return resolve(url)
    # last resort: look the video up in the channel's video list
    if slug:
        for it in extract_list(get_json(EP_VIDEOS.format(slug=slug), quiet=True)):
            v = it.get('video') or {}
            if (v.get('uuid') or it.get('uuid')) == uuid:
                url = it.get('source') or v.get('source')
                if url:
                    return resolve(url)
    notify('Could not get video source (see kodi.log)', xbmcgui.NOTIFICATION_ERROR)
    fail()


# ---------------------------------------------------------------- router
def router(query):
    p = dict(urllib.parse.parse_qsl(query))
    mode = p.get('mode')
    page = int(p.get('page', 1))
    if mode is None:
        root()
    elif mode == 'live':
        live(page, p.get('cat'))
    elif mode == 'categories':
        categories(page)
    elif mode == 'favorites':
        favorites()
    elif mode == 'search':
        search()
    elif mode == 'channel':
        channel(p['slug'])
    elif mode == 'vods':
        vods(p['slug'])
    elif mode == 'clips':
        clips(p['slug'])
    elif mode == 'play_live':
        play_live(p['slug'])
    elif mode == 'play_vod':
        play_vod(p['uuid'], p.get('slug'))
    elif mode == 'play_url':
        resolve(p['url'])
    elif mode in ('fav_add', 'fav_remove'):
        favs = load_favs()
        slug = p['slug']
        if mode == 'fav_add' and slug not in favs:
            favs.append(slug)
        elif mode == 'fav_remove' and slug in favs:
            favs.remove(slug)
        save_favs(favs)
        notify('Favourites updated')
        xbmc.executebuiltin('Container.Refresh')


if __name__ == '__main__':
    router(sys.argv[2][1:])
