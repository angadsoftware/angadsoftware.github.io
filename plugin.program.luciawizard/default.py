# -*- coding: utf-8 -*-
import hashlib, json, os, shutil, subprocess, sys, time, zipfile
import urllib.request
from urllib.parse import urlencode, parse_qsl

import xbmc, xbmcaddon, xbmcgui, xbmcplugin, xbmcvfs

BUILDS_URL = "https://raw.githubusercontent.com/angadsoftware/zeon-builds/refs/heads/main/builds.json"

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo("id")
HANDLE = int(sys.argv[1]) if len(sys.argv) > 1 else -1
BASE = sys.argv[0]

HOME = xbmcvfs.translatePath("special://home/")
TEMP = xbmcvfs.translatePath("special://temp/")


def log(msg):
    xbmc.log("[%s] %s" % (ADDON_ID, msg), xbmc.LOGINFO)


def fetch_builds():
    try:
        req = urllib.request.Request(BUILDS_URL, headers={"User-Agent": "Kodi"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        log("Could not load builds: %s" % e)
        xbmcgui.Dialog().ok("Lucia Wizard", "Could not load the build list.\n%s" % e)
        return []


def list_builds():
    for b in fetch_builds():
        label = "%s  [v%s]" % (b["name"], b.get("version", "?"))
        li = xbmcgui.ListItem(label=label)
        try:
            li.getVideoInfoTag().setPlot(b.get("description", ""))
        except Exception:
            li.setInfo("video", {"plot": b.get("description", "")})
        if b.get("icon"):
            li.setArt({"icon": b["icon"], "thumb": b["icon"]})
        url = "%s?%s" % (BASE, urlencode({"action": "install", "name": b["name"], "version": b.get("version", "")}))
        xbmcplugin.addDirectoryItem(HANDLE, url, li, isFolder=False)
    xbmcplugin.endOfDirectory(HANDLE)


def download(url, dest):
    dp = xbmcgui.DialogProgress()
    dp.create("Lucia Wizard", "Downloading...")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Kodi"})
        with urllib.request.urlopen(req, timeout=30) as r, open(dest, "wb") as f:
            total = int(r.headers.get("Content-Length", 0))
            done = 0
            while True:
                if dp.iscanceled():
                    return False
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if total:
                    dp.update(int(done * 100 / total),
                              "Downloading... %.1f / %.1f MB" % (done / 1048576, total / 1048576))
        return True
    except Exception as e:
        xbmcgui.Dialog().ok("Lucia Wizard", "Download failed:\n%s" % e)
        return False
    finally:
        dp.close()



def verify_zip(path, expected_sha256=None):
    """Check the download BEFORE anything is wiped. Returns (ok, message)."""
    if expected_sha256:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        if h.hexdigest().lower() != expected_sha256.strip().lower():
            return False, "Checksum mismatch - the download is corrupt or has been changed."
    if not zipfile.is_zipfile(path):
        return False, "The downloaded file is not a valid zip."
    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None:
            return False, "The zip is damaged."
        names = z.namelist()
    if not any(n.startswith(("addons/", "userdata/")) for n in names):
        return False, "This zip is not a Kodi build (no addons/ or userdata/ folder)."
    if any(n.startswith("/") or ".." in n.split("/") for n in names):
        return False, "The zip contains unsafe paths."
    return True, ""


def _remove(path):
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.remove(path)
        return True
    except Exception as e:
        log("Could not delete %s: %s" % (path, e))
        return False


def wipe_all(dp, lo=0, hi=20):
    """Delete everything in addons/ and userdata/ EXCEPT this wizard
    (addons/<wizard> and userdata/addon_data/<wizard>). Locked files are skipped.
    Reports progress on dp between lo% and hi%. Returns how many items could not be removed."""
    targets = []
    addons = os.path.join(HOME, "addons")
    userdata = os.path.join(HOME, "userdata")

    if os.path.isdir(addons):
        targets += [os.path.join(addons, n) for n in os.listdir(addons) if n != ADDON_ID]
    if os.path.isdir(userdata):
        for name in os.listdir(userdata):
            path = os.path.join(userdata, name)
            if name == "addon_data" and os.path.isdir(path):
                targets += [os.path.join(path, sub) for sub in os.listdir(path) if sub != ADDON_ID]
            else:
                targets.append(path)

    failed = 0
    total = max(len(targets), 1)
    for i, path in enumerate(targets):
        dp.update(lo + int((hi - lo) * i / total),
                  "Removing old files...\n%s" % os.path.basename(path)[:60])
        if not _remove(path):
            failed += 1
    dp.update(hi, "Removing old files...\nDone")
    log("Wipe finished, %d items could not be removed" % failed)
    return failed


def extract(zip_path, dp, lo=20, hi=100):
    """Unpack the build into Kodi's home folder with live progress (by size, so big files
    move the bar smoothly). Returns how many files could not be written."""
    skipped = 0
    with zipfile.ZipFile(zip_path) as z:
        members = [m for m in z.infolist()
                   if "__MACOSX" not in m.filename and not m.filename.endswith(".DS_Store")
                   # never overwrite the wizard itself
                   and ("addons/%s" % ADDON_ID) not in m.filename
                   and ("addon_data/%s" % ADDON_ID) not in m.filename]
        total_bytes = max(sum(m.file_size for m in members), 1)
        done_bytes, last_ui = 0, 0.0
        for n, m in enumerate(members, 1):
            try:
                z.extract(m, HOME)
            except Exception as e:
                skipped += 1
                log("Skip %s: %s" % (m.filename, e))
            done_bytes += m.file_size
            now = time.monotonic()
            if now - last_ui >= 0.1 or n == len(members):   # ~10 UI updates per second at most
                last_ui = now
                pct = lo + int((hi - lo) * done_bytes / total_bytes)
                dp.update(min(pct, hi),
                          "Installing build...  %d / %d files\n%s" % (n, len(members), m.filename[-60:]))
    dp.update(hi, "Installing build...\nDone")
    log("Extract finished, %d skipped" % skipped)
    return skipped


def relaunch_plan():
    """Work out how to start Kodi again after we exit. Returns (argv, popen_kwargs) or None
    where this is not possible (Android, iOS/tvOS, unknown installs)."""
    try:
        base = xbmcvfs.translatePath("special://xbmc/")
        quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if sys.platform == "darwin":
            app = base[: base.index(".app") + 4]
            return (["/bin/sh", "-c", "sleep 3; open '%s'" % app.replace("'", "'\\''")],
                    dict(quiet, start_new_session=True))
        if os.name == "nt":
            exe = os.path.join(base, "kodi.exe")
            if os.path.isfile(exe):
                return (["cmd", "/c", 'ping -n 4 127.0.0.1 >nul & start "" "%s"' % exe],
                        dict(quiet, creationflags=0x08000000 | 0x00000200))   # no window | new group
        elif sys.platform.startswith("linux") and not os.path.exists("/system/build.prop"):
            exe = shutil.which("kodi") or shutil.which("kodi-standalone")
            if exe:
                return (["/bin/sh", "-c", "sleep 3; exec '%s'" % exe.replace("'", "'\\''")],
                        dict(quiet, start_new_session=True))
    except Exception as e:
        log("No relaunch available: %s" % e)
    return None


def install(name, version):
    dlg = xbmcgui.Dialog()
    b = next((x for x in fetch_builds()
              if x.get("name") == name and str(x.get("version", "")) == str(version)), None)
    if b is None:
        dlg.ok("Lucia Wizard", "That build is no longer in the list. Please reopen the wizard.")
        return

    # Deleting the skin that is currently on screen can crash Kodi half-way through.
    if xbmc.getSkinDir() != "skin.estuary":
        dlg.ok("Lucia Wizard",
               "Please switch to the default skin (Estuary) first:\n"
               "Settings > Interface > Skin.\nNothing was changed.")
        return

    if not dlg.yesno("Install %s?" % b["name"],
                     "This will COMPLETELY WIPE all your addons, settings, "
                     "logins and data, then replace them with this build. "
                     "Only this wizard is kept.\n\n"
                     "This cannot be undone. Continue?",
                     yeslabel="Wipe & install", nolabel="Cancel"):
        return

    zip_path = os.path.join(TEMP, "build.zip")
    if not download(b["url"], zip_path):
        _remove(zip_path)
        return
    ok, why = verify_zip(zip_path, b.get("sha256"))
    if not ok:
        _remove(zip_path)
        dlg.ok("Lucia Wizard", "Nothing was changed.\n%s" % why)
        return
    dp = xbmcgui.DialogProgress()
    dp.create("Lucia Wizard", "Preparing...")
    try:
        not_removed = wipe_all(dp, 0, 20)
        not_installed = extract(zip_path, dp, 20, 100)
    finally:
        dp.close()
    _remove(zip_path)

    plan = relaunch_plan()
    note = ""
    if not_removed or not_installed:
        note = ("\n\n%d old item(s) could not be removed and %d file(s) could not be written "
                "(see kodi.log). Check everything works." % (not_removed, not_installed))
    if plan:
        dlg.ok("Lucia Wizard", "Build installed.\nKodi will now restart to finish setup." + note)
    else:
        dlg.ok("Lucia Wizard", "Build installed.\nKodi will now close - please reopen it to finish setup." + note)

    # Start the relaunch helper (it waits a few seconds), then exit immediately. A normal quit
    # would make Kodi save its old in-memory settings over the build's guisettings.xml.
    if plan:
        try:
            subprocess.Popen(plan[0], **plan[1])
        except Exception as e:
            log("Relaunch failed: %s" % e)
    try:
        os._exit(0)
    except Exception:
        xbmc.executebuiltin("Quit")


def router():
    params = dict(parse_qsl(sys.argv[2][1:])) if len(sys.argv) > 2 else {}
    if params.get("action") == "install":
        install(params.get("name", ""), params.get("version", ""))
    else:
        list_builds()


router()
