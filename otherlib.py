"""Games that are not Steam's: the Epic Games Launcher's (both the old and the new launcher) and the
ones added by path. Also what Steam does for its own games but nobody does for these: telling which
one is running and keeping its play time. Standard library only.
"""

import json
import os
import time
import urllib.request
import uuid

import steamlib

EPIC, CUSTOM, STEAM = "epic", "custom", "steam"
SOURCE_NAMES = {STEAM: "Steam", EPIC: "Epic Games", CUSTOM: "Added by you"}


def _read_json(path):
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# --- Epic Games --------------------------------------------------------------------------------

def epic_paths():
    """Where the two launchers keep their data."""
    program_data = os.environ.get("ProgramData") or r"C:\ProgramData"
    local = os.environ.get("LOCALAPPDATA") or ""
    return {"manifests": os.path.join(program_data, "Epic", "EpicGamesLauncher", "Data", "Manifests"),
            "v2": os.path.join(local, "com.epicgames.eglv2") if local else ""}


def epic_launcher_exe():
    """The installed launcher's program (its icon marks Epic games), or ""."""
    found = []
    command = None
    if steamlib.winreg is not None:
        command = steamlib._reg(steamlib.winreg.HKEY_CLASSES_ROOT, r"com.epicgames.launcher\shell\open\command", "")
    if command:
        text = str(command).strip()
        found.append(text[1:].split('"')[0] if text.startswith('"') else text.split(" %")[0])
    local, programs = os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles(x86)")
    if local:
        found.append(os.path.join(local, "Epic Games", "Launcher", "EpicGamesLauncher.exe"))
    if programs:
        found.append(os.path.join(programs, "Epic Games", "Launcher", "Portal", "Binaries", "Win64",
                                  "EpicGamesLauncher.exe"))
    return next((p for p in found if os.path.isfile(p)), "")


def epic_user(paths=None):
    """The display name of the account signed in to the new Epic launcher, or "". Only that field is
    taken: not the email, and the token file next to it is never opened."""
    paths = paths or epic_paths()
    data = _read_json(os.path.join(paths["v2"], "auth", "auth.json")) if paths["v2"] else None
    try:
        return str(data["prod"]["account_info"]["display_name"] or "").strip()
    except (KeyError, TypeError):
        return ""


def epic_signature(paths=None):
    """Changes when Epic installs or removes something, or signs in or out."""
    paths = paths or epic_paths()
    out = []
    for path in (paths["manifests"], os.path.join(paths["v2"], "installations.jsonl"),
                 os.path.join(paths["v2"], "auth", "auth.json")):
        try:
            out.append(os.stat(path).st_mtime_ns)
        except OSError:
            out.append(0)
    return tuple(out)


def _v2_installs(folder):
    """The new launcher's journal: one JSON object a line, a later line replacing an earlier one."""
    entries = {}
    try:
        with open(os.path.join(folder, "installations.jsonl"), encoding="utf-8-sig", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        key = row.get("installationId") if isinstance(row, dict) else None
        if not key:
            continue
        if row.get("removed") or row.get("deleted") or row.get("uninstalled"):
            entries.pop(key, None)
        else:
            entries[key] = row
    return list(entries.values())


_catalog_cache = {}


def _v2_catalog(folder):
    """{item id: catalog entry} from the new launcher's cache (titles and pictures)."""
    path = os.path.join(folder, "cache", "prod", "catalog-cache.json")
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return {}
    cached = _catalog_cache.get(path)
    if cached and cached[0] == stamp:
        return cached[1]
    items = (_read_json(path) or {}).get("items") or {}
    out = {k: v.get("item") or {} for k, v in items.items() if isinstance(v, dict)}
    _catalog_cache[path] = (stamp, out)
    return out


def _epic_pictures(item, folder):
    """{"portrait"/"wide": a file in the launcher's cache, or its web address}."""
    out = {}
    for image in item.get("keyImages") or []:
        kind = {"DieselGameBoxTall": "portrait", "DieselGameBox": "wide"}.get(image.get("type"))
        if not kind:
            continue
        local = os.path.join(folder, "images", f"{image.get('md5')}.jpg")
        out[kind] = local if os.path.isfile(local) else str(image.get("url") or "")
    return out


def _epic_game(artifact, namespace, item_id, name, folder, exe, ready):
    return {"appid": "epic:" + artifact, "name": name, "source": EPIC, "folder": folder, "owner": "", "ready": ready,
            "exe": os.path.join(folder, exe) if exe else "", "pictures": {},
            "url": f"com.epicgames.launcher://apps/{namespace}%3A{item_id}%3A{artifact}?action=launch&silent=true"}


def epic_games(paths=None):
    """Installed Epic games: {"epic:<artifact id>": game}. Add-ons and Unreal Engine are left out."""
    paths = paths or epic_paths()
    games = {}
    catalog = _v2_catalog(paths["v2"]) if paths["v2"] else {}

    try:                                                     # the old launcher: one .item file a game
        names = os.listdir(paths["manifests"])
    except OSError:
        names = []
    for fn in names:
        m = _read_json(os.path.join(paths["manifests"], fn)) if fn.endswith(".item") else None
        if not isinstance(m, dict):
            continue
        artifact, folder = str(m.get("AppName") or ""), str(m.get("InstallLocation") or "")
        if not artifact or artifact.startswith("UE_") or (m.get("MainGameAppName") or artifact) != artifact:
            continue
        if not steamlib._has_files(folder):
            continue
        game = _epic_game(artifact, m.get("CatalogNamespace", ""), m.get("CatalogItemId", ""),
                          str(m.get("DisplayName") or os.path.basename(folder)), os.path.normpath(folder),
                          str(m.get("LaunchExecutable") or ""), not m.get("bIsIncompleteInstall"))
        game["pictures"] = _epic_pictures(catalog.get(str(m.get("CatalogItemId")), {}), paths["v2"])
        games[game["appid"]] = game

    for row in _v2_installs(paths["v2"]) if paths["v2"] else []:
        artifact, folder = str(row.get("artifactId") or ""), str(row.get("dir") or "")
        item = catalog.get(str(row.get("itemId")), {})
        if not artifact or artifact.startswith("UE_") or item.get("mainGameItem"):
            continue
        exe = str(row.get("launchExecutable") or "")
        # a first download has no program yet; an update of an installed game still has it
        if not steamlib._has_files(folder) or (exe and not os.path.isfile(os.path.join(folder, exe))):
            continue
        game = _epic_game(artifact, row.get("namespace", ""), row.get("itemId", ""),
                          str(item.get("title") or os.path.basename(os.path.normpath(folder))),
                          os.path.normpath(folder), exe, bool(row.get("complete", True)))
        game["pictures"] = _epic_pictures(item, paths["v2"])
        games[game["appid"]] = game
    return games


def epic_cover_files(appid, art_dir):
    """The covers already made for an Epic game."""
    out = {}
    for kind in ("portrait", "header", "hero"):
        path = f"{epic_cover_key(appid, art_dir)}_{kind}.png"
        if os.path.isfile(path):
            out[kind] = path
    return out


def epic_cover_key(appid, art_dir):
    return os.path.join(art_dir, "epic_" + "".join(c for c in appid[5:] if c.isalnum() or c in "-_"))


def _fetch(url, target, timeout=8):
    if os.path.isfile(target):
        return target
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "fenn-game-hub"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(data)
        return target
    except (OSError, ValueError):
        return ""


def epic_cover_sources(game, art_dir):
    """{kind: picture file} to make this game's covers from, downloading what the launcher lacks."""
    files = {}
    for kind, where in game.get("pictures", {}).items():
        if where.startswith("https://"):
            size = "?w=600&h=800&resize=1" if kind == "portrait" else "?w=960&h=540&resize=1"
            where = _fetch(where + size, f"{epic_cover_key(game['appid'], art_dir)}_{kind}.src")
        if where and os.path.isfile(where):
            files[kind] = where
    tall = files.get("portrait") or files.get("wide")
    wide = files.get("wide") or files.get("portrait")
    return {"portrait": tall, "header": wide, "hero": wide} if tall else {}


# --- games added by path -------------------------------------------------------------------------

def new_custom(path, name, target, arguments=""):
    return {"id": "custom:" + uuid.uuid4().hex[:10], "name": name, "path": path, "target": target,
            "arguments": arguments, "art": {}}


def custom_games(entries):
    """The saved entries as games."""
    games = {}
    for e in entries:
        path = e.get("path") or ""
        target = e.get("target") or path
        games[e["id"]] = {"appid": e["id"], "name": e.get("name") or os.path.basename(path), "source": CUSTOM,
                          "path": path, "exe": target if target.lower().endswith(".exe") else "",
                          "folder": os.path.dirname(target) if "://" not in target else "", "owner": "",
                          "ready": os.path.isfile(path), "missing": not os.path.isfile(path)}
    return games


# --- running, play time, starting ----------------------------------------------------------------

def _shared_folder(folder):
    """A folder that holds much more than one game, so a program in it says nothing."""
    low = os.path.normpath(folder).lower().rstrip("\\/")
    if len(low) <= 3:
        return True
    home = os.path.expanduser("~").lower()
    shared = [home, os.environ.get("SystemRoot"), os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
              os.environ.get("ProgramData"), os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA")]
    shared += [os.path.join(home, d) for d in ("desktop", "downloads", "documents")]
    windows = (os.environ.get("SystemRoot") or r"c:\windows").lower() + os.sep
    return low.startswith(windows) or low in {os.path.normpath(s).lower() for s in shared if s} \
        or os.path.basename(low) in ("games", "shortcuts")


def running_games(games, processes):
    """Ids of the non-Steam games that have a program running. processes: [(pid, exe path)]."""
    others = [g for g in games.values() if g.get("source") != STEAM]
    folders = [os.path.normpath(g["folder"]).lower() for g in others if g.get("folder")]
    paths = [exe.lower() for _, exe in processes]
    found = []
    for g in others:
        exe = os.path.normpath(g["exe"]).lower() if g.get("exe") else ""
        folder = os.path.normpath(g["folder"]).lower() if g.get("folder") else ""
        if folder and (folders.count(folder) > 1 or _shared_folder(folder)):
            folder = ""
        if any(p == exe or (folder and p.startswith(folder + os.sep)) for p in paths):
            found.append(g["appid"])
    return found


class Plays:
    """When each non-Steam game was last played and for how long, counted while the plugin runs."""

    def __init__(self, data, save):
        self.data = data if isinstance(data, dict) else {}      # appid -> {"last": unix time, "sec": seconds}
        self.save = save
        self.seen = {}                                          # appid -> when it was last seen running
        self.since = {}                                         # appid -> when this session began
        self.saved_at = 0.0

    def get(self, appid):
        """(last played, minutes)."""
        row = self.data.get(appid) or {}
        return int(row.get("last", 0)), int(row.get("sec", 0) // 60)

    def started(self, appid, now=None):
        row = self.data.setdefault(appid, {"last": 0, "sec": 0})
        row["last"] = int(now or time.time())
        self.save(self.data)

    def update(self, running, now=None):
        """running: ids seen now. Returns the one started most recently, or ""."""
        now = now or time.time()
        ended = [a for a in self.seen if a not in running]
        for appid in running:
            row = self.data.setdefault(appid, {"last": 0, "sec": 0})
            if appid in self.seen:
                row["sec"] += min(60.0, max(0.0, now - self.seen[appid]))     # a sleeping PC is not play
            else:
                self.since[appid] = now
            row["last"] = int(now)
            self.seen[appid] = now
        for appid in ended:
            del self.seen[appid]
            self.since.pop(appid, None)
        if ended or (running and now - self.saved_at > 30):
            self.saved_at = now
            self.save(self.data)
        return max(self.since, key=self.since.get) if self.since else ""

    def forget(self, appid):
        if self.data.pop(appid, None) is not None:
            self.save(self.data)


def launch(game, dry=False, log=lambda m: None):
    """Starts a non-Steam game. Raises OSError when Windows cannot."""
    target = game.get("url") or game.get("path")
    log(("[dry] " if dry else "") + f"start {target}")
    if dry:
        return
    if game["source"] == EPIC or not game.get("folder"):
        os.startfile(target)
        return
    try:
        os.startfile(target, cwd=os.path.dirname(target))      # Python 3.10+
    except TypeError:
        os.startfile(target)
