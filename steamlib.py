"""Steam on this PC: where it is, its games and accounts, who is signed in, what is running,
and the commands that switch account and start a game. Standard library only (Windows).

Everything that changes something (closing Steam, signing in, starting a game) goes through
`Runner`, so the tests and the "dry run" mode can look at the commands without running them.
"""

import ctypes
import json
import os
import re
import struct
import subprocess
import sys
import time
import urllib.request

try:
    import winreg
except ImportError:          # not Windows: the readers below just find nothing
    winreg = None

NO_WINDOW = 0x08000000
STEAMID_BASE = 76561197960265728          # a SteamID64 is this plus the account id
TOOL_NAMES = ("steamworks common redistributables",)
TOOL_PATTERN = re.compile(r"^(proton(\b|[\s_-]*\d|[\s_-]*experimental|[\s_-]*hotfix)|steam linux runtime|"
                          r"ge-proton)", re.I)
HIDDEN_APPS = {"228980", "480"}           # Steamworks redistributables, Spacewar


# --- VDF (Valve's text format) -------------------------------------------------------------

_TOKEN = re.compile(r'"((?:\\.|[^"\\])*)"|([{}])')


def parse_vdf(text):
    """Nested dicts from Valve's key/value text. Repeated keys keep the last value."""
    root = {}
    stack = [root]
    key = None
    for m in _TOKEN.finditer(text):
        word, brace = m.group(1), m.group(2)
        if brace == "{":
            if key is None:
                key = ""
            child = {}
            stack[-1][key] = child
            stack.append(child)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        else:
            word = re.sub(r"\\(.)", lambda g: {"n": "\n", "t": "\t"}.get(g.group(1), g.group(1)), word)
            if key is None:
                key = word
            else:
                stack[-1][key] = word
                key = None
    return root


def ci(node, key, default=None):
    """node[key] ignoring the case of the key (Steam is not consistent about it)."""
    if not isinstance(node, dict):
        return default
    if key in node:
        return node[key]
    low = key.lower()
    for k, v in node.items():
        if k.lower() == low:
            return v
    return default


def read_vdf(path):
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            return parse_vdf(f.read())
    except OSError:
        return {}


# --- where Steam is ------------------------------------------------------------------------

def _reg(hive, path, name):
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(hive, path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def steam_root():
    """Steam's install folder, or "" when it is not installed."""
    candidates = []
    if winreg is not None:
        for hive, path, name in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                                 (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                                 (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath")):
            value = _reg(hive, path, name)
            if value:
                candidates.append(str(value))
    for var in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(var)
        if base:
            candidates.append(os.path.join(base, "Steam"))
    for c in candidates:
        c = os.path.normpath(c.strip().strip('"'))
        if os.path.isfile(os.path.join(c, "steam.exe")):
            return c
    return ""


def libraries(root):
    """Every Steam library folder (the install folder first)."""
    found = [root]
    data = read_vdf(os.path.join(root, "steamapps", "libraryfolders.vdf"))
    folders = ci(data, "libraryfolders", {})
    for _, entry in sorted(folders.items(), key=lambda kv: kv[0]):
        path = ci(entry, "path") if isinstance(entry, dict) else None
        if path and os.path.isdir(path):
            found.append(os.path.normpath(path))
    seen, unique = set(), []
    for p in found:
        if p.lower() not in seen:
            seen.add(p.lower())
            unique.append(p)
    return unique


# --- accounts --------------------------------------------------------------------------------

def accounts(root):
    """The accounts Steam remembers on this PC, most recently used first.
    Each: account (login name), persona (display name), steamid, accountid, avatar (file or "")."""
    data = read_vdf(os.path.join(root, "config", "loginusers.vdf"))
    out = []
    for steamid, info in ci(data, "users", {}).items():
        if not (steamid.isdigit() and isinstance(info, dict)):
            continue
        name = ci(info, "AccountName", "")
        if not name:
            continue
        avatar = ""
        for ext in ("png", "jpg"):
            p = os.path.join(root, "config", "avatarcache", f"{steamid}.{ext}")
            if os.path.isfile(p):
                avatar = p
                break
        stamp = ci(info, "Timestamp", "0")
        out.append({"account": name, "persona": ci(info, "PersonaName", name) or name, "steamid": steamid,
                    "accountid": int(steamid) - STEAMID_BASE, "avatar": avatar,
                    "stamp": int(stamp) if stamp.isdigit() else 0})
    out.sort(key=lambda a: -a["stamp"])
    return out


def _alive(pid):
    if not pid:
        return False
    try:
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x1000 | 0x100000, False, int(pid))        # query limited + synchronize
        if not handle:
            return False
        try:
            return k32.WaitForSingleObject(handle, 0) == 0x102              # still running
        finally:
            k32.CloseHandle(handle)
    except (OSError, AttributeError):
        return False


def signed_in():
    """(account id of the signed-in user or 0, whether Steam is running)."""
    pid = _reg(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess", "pid") if winreg else None
    user = _reg(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess", "ActiveUser") if winreg else None
    running = _alive(pid)
    return (int(user) if running and user else 0), running


def running_app():
    """App id of the game Steam says is running (0 for none)."""
    value = _reg(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "RunningAppID") if winreg else None
    return int(value or 0)


# --- games -----------------------------------------------------------------------------------

def is_tool(name, appid):
    return str(appid) in HIDDEN_APPS or name.strip().lower() in TOOL_NAMES or bool(TOOL_PATTERN.match(name.strip()))


def _has_files(folder):
    """True when the folder exists and holds something."""
    try:
        with os.scandir(folder) as entries:
            return next(entries, None) is not None
    except OSError:
        return False


# --- what Steam knows about each app ---------------------------------------------------------

COMPONENTS = ("config",)                     # Steam's own runtime parts, never something to start
_info_cache = {}


def app_info(root, appids):
    """{appid: {"type": "Game" / "Tool" / …, "exes": [launch programs, relative to the game folder]}}
    from Steam's own appinfo cache (a binary VDF). Apps it does not list, or a file in a format this
    cannot read, are simply left out."""
    path = os.path.join(root or "", "appcache", "appinfo.vdf")
    wanted = {int(a) for a in appids}
    try:
        stamp = (os.path.getmtime(path), frozenset(wanted))
        if _info_cache.get(path, (None,))[0] == stamp:
            return _info_cache[path][1]
        with open(path, "rb") as f:
            data = f.read()
        out = _read_app_info(data, wanted)
    except (OSError, ValueError, KeyError, IndexError, struct.error):
        return {}
    _info_cache[path] = (stamp, out)
    return out


def _read_app_info(data, wanted):
    magic = struct.unpack_from("<I", data, 0)[0]
    if magic not in (0x07564427, 0x07564428, 0x07564429):
        raise ValueError("unknown appinfo format")
    pos, strings = 8, None
    if magic == 0x07564429:                       # key names are kept once, in a table at the end
        table = struct.unpack_from("<q", data, pos)[0]
        pos += 8
        strings = data[table + 4:].split(b"\0")[:struct.unpack_from("<I", data, table)[0]]
    header = 4 + 4 + 8 + 20 + 4 + (20 if magic >= 0x07564428 else 0)    # between size and the data
    out = {}
    while True:
        appid = struct.unpack_from("<I", data, pos)[0]
        if appid == 0:
            return out
        size = struct.unpack_from("<I", data, pos + 4)[0]
        if appid in wanted:
            node = _binary_vdf(data, pos + 8 + header, strings)[0]
            info = node.get("appinfo", node)
            exes = []
            for entry in info.get("config", {}).get("launch", {}).values():
                systems = str(entry.get("config", {}).get("oslist", ""))
                exe = str(entry.get("executable", ""))
                if exe and (not systems or "windows" in systems):
                    exes.append(exe)
            out[str(appid)] = {"type": str(info.get("common", {}).get("type", "")), "exes": exes}
        pos += 8 + size


def _binary_vdf(data, pos, strings):
    out = {}
    while True:
        kind = data[pos]
        pos += 1
        if kind == 8:
            return out, pos
        if strings is None:
            end = data.index(b"\0", pos)
            key, pos = data[pos:end].decode("utf-8", "replace"), end + 1
        else:
            key = strings[struct.unpack_from("<I", data, pos)[0]].decode("utf-8", "replace")
            pos += 4
        if kind == 0:
            out[key], pos = _binary_vdf(data, pos, strings)
        elif kind == 1:
            end = data.index(b"\0", pos)
            out[key], pos = data[pos:end].decode("utf-8", "replace"), end + 1
        elif kind in (2, 3, 4, 6):
            out[key], pos = struct.unpack_from("<i", data, pos)[0], pos + 4
        elif kind in (7, 10):
            out[key], pos = struct.unpack_from("<q", data, pos)[0], pos + 8
        else:
            raise ValueError("unknown value type")


def real_games(games, info):
    """Everything installed stays (games, demos, tools, programs). Dropped: Steam's own components,
    and whatever has lost its launch program (deleted, with some files left behind). Size plays no
    part."""
    out = {}
    for appid, game in games.items():
        meta = info.get(appid)
        if meta:
            if meta["type"].lower() in COMPONENTS:
                continue
            programs = [e for e in meta["exes"] if "://" not in e]
            if (game["ready"] and programs and len(programs) == len(meta["exes"])
                    and not any(os.path.isfile(os.path.join(game["folder"], e.replace("\\", os.sep))) for e in programs)):
                continue
        out[appid] = game
    return out


def library_signature(libs):
    """Changes when a game is added or removed (by Steam or by hand): the change times of every
    library's steamapps folder and its common folder. A handful of stats, cheap enough per tick."""
    out = []
    for lib in libs:
        for folder in (os.path.join(lib, "steamapps"), os.path.join(lib, "steamapps", "common")):
            try:
                out.append(os.stat(folder).st_mtime_ns)
            except OSError:
                out.append(0)
    return tuple(out)


def installed_games(libs):
    """Installed games across every library: dict appid -> {appid, name, owner, folder, library, ready}."""
    games = {}
    for lib in libs:
        steamapps = os.path.join(lib, "steamapps")
        try:
            names = os.listdir(steamapps)
        except OSError:
            continue
        for fn in names:
            if not (fn.startswith("appmanifest_") and fn.endswith(".acf")):
                continue
            state = ci(read_vdf(os.path.join(steamapps, fn)), "AppState", {})
            appid, name = str(ci(state, "appid", "")), ci(state, "name", "")
            if not appid.isdigit() or not name or is_tool(name, appid):
                continue
            flags = ci(state, "StateFlags", "0")
            folder = os.path.join(steamapps, "common", ci(state, "installdir", ""))
            if not _has_files(folder):             # the files are gone (deleted by hand): Steam can't start it
                continue
            games[appid] = {"appid": appid, "name": name, "owner": str(ci(state, "LastOwner", "")),
                            "folder": folder,
                            "library": lib, "ready": bool(int(flags) & 4) if flags.isdigit() else True}
    return games


_stats_cache = {}


def play_stats(root, accountid):
    """{appid: (last played unix time, minutes played)} from an account's local Steam config."""
    path = os.path.join(root, "userdata", str(accountid), "config", "localconfig.vdf")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    cached = _stats_cache.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    node = read_vdf(path)
    for key in ("UserLocalConfigStore", "Software", "Valve", "Steam", "apps"):
        node = ci(node, key, {})
    out = {}
    for appid, info in node.items():
        if not (appid.isdigit() and isinstance(info, dict)):
            continue
        last, mins = ci(info, "LastPlayed", "0"), ci(info, "Playtime", "0")
        if last.isdigit() and int(last) > 0 or mins.isdigit() and int(mins) > 0:
            out[appid] = (int(last) if last.isdigit() else 0, int(mins) if mins.isdigit() else 0)
    _stats_cache[path] = (mtime, out)
    return out


_ART_FILES = {"portrait": ("library_capsule.jpg", "library_600x900.jpg", "library_capsule.png"),
              "header": ("library_header.jpg", "header.jpg"),
              "hero": ("library_hero.jpg",)}


def logo_path(root):
    """Steam's own logo (a 128 px picture shipped with Steam), or "" when it is not there."""
    if not root:
        return ""
    for name in ("steam_tray_posix.png",):
        path = os.path.join(root, "public", name)
        if os.path.isfile(path):
            return path
    return ""


def artwork(root, appid, art_dir=None):
    """Local files of the game's pictures: {portrait, header, hero} (a missing one is absent).
    Looks in Steam's own cache first, then in art_dir (pictures this plugin downloaded)."""
    found = {}
    base = os.path.join(root, "appcache", "librarycache")
    folders = [os.path.join(base, appid)]
    try:
        folders += [os.path.join(folders[0], d) for d in os.listdir(folders[0])
                    if os.path.isdir(os.path.join(folders[0], d))]
    except OSError:
        pass
    for kind, names in _ART_FILES.items():
        for folder in folders:
            for name in names:
                p = os.path.join(folder, name)
                if os.path.isfile(p):
                    found[kind] = p
                    break
            if kind in found:
                break
        else:
            for name in names:       # the older flat layout: librarycache/<appid>_<name>
                p = os.path.join(base, f"{appid}_{name}")
                if os.path.isfile(p):
                    found[kind] = p
                    break
    if art_dir:
        for kind in ("portrait", "header"):
            p = os.path.join(art_dir, f"{appid}_{kind}.jpg")
            if kind not in found and os.path.isfile(p):
                found[kind] = p
    return found


CDN = "https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/{file}"
CDN_FILES = {"portrait": "library_600x900.jpg", "header": "header.jpg"}


def download_art(appid, art_dir, timeout=8):
    """Fetches the portrait and header of a game Steam has no pictures for. Returns what it saved."""
    os.makedirs(art_dir, exist_ok=True)
    saved = {}
    for kind, remote in CDN_FILES.items():
        target = os.path.join(art_dir, f"{appid}_{kind}.jpg")
        if os.path.isfile(target):
            saved[kind] = target
            continue
        try:
            req = urllib.request.Request(CDN.format(appid=appid, file=remote), headers={"User-Agent": "fenn-game-hub"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
            if data[:3] == b"\xff\xd8\xff" and len(data) > 1000:
                with open(target, "wb") as f:
                    f.write(data)
                saved[kind] = target
        except (OSError, ValueError):
            continue
    return saved


# --- processes -----------------------------------------------------------------------------

def _process_paths():
    """[(pid, exe path)] of every process, through the Windows toolhelp API."""
    from ctypes import wintypes

    class ENTRY(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * 260)]

    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)
    out = []
    if not snap or snap == wintypes.HANDLE(-1).value:
        return out
    entry = ENTRY()
    entry.dwSize = ctypes.sizeof(ENTRY)
    ok = k32.Process32FirstW(snap, ctypes.byref(entry))
    buf = ctypes.create_unicode_buffer(1024)
    while ok:
        pid = entry.th32ProcessID
        handle = k32.OpenProcess(0x1000, False, pid)
        if handle:
            size = wintypes.DWORD(1024)
            if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                out.append((pid, buf.value))
            k32.CloseHandle(handle)
        ok = k32.Process32NextW(snap, ctypes.byref(entry))
    k32.CloseHandle(snap)
    return out


def game_processes(libs):
    """PIDs of programs running from inside a library's steamapps\\common (the games)."""
    roots = [os.path.join(lib, "steamapps", "common").lower() + os.sep for lib in libs]
    return [pid for pid, exe in _process_paths() if any(exe.lower().startswith(r) for r in roots)]


# --- doing things ----------------------------------------------------------------------------

class Runner:
    """The commands that change something. `dry` only records them in `.log`."""

    def __init__(self, root, dry=False, log=None):
        self.root, self.dry, self.log = root, dry, log or (lambda m: None)
        self.exe = os.path.join(root, "steam.exe")

    def _note(self, message):
        self.log(("[dry] " if self.dry else "") + message)

    def launch(self, appid):
        self._note(f"steam://run/{appid}")
        if not self.dry:
            os.startfile(f"steam://run/{appid}")

    def close_games(self, pids):
        for pid in pids:
            self._note(f"close game process {pid}")
            if not self.dry:
                subprocess.run(["taskkill", "/PID", str(pid), "/T"], capture_output=True, creationflags=NO_WINDOW)
        deadline = time.time() + 6
        while not self.dry and time.time() < deadline and any(_alive(p) for p in pids):
            time.sleep(0.25)
        for pid in pids:
            if not self.dry and _alive(pid):
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)

    def shutdown_steam(self, timeout=25):
        """Asks Steam to quit and waits for it; kills it if it will not."""
        self._note("steam.exe -shutdown")
        if self.dry:
            return True
        subprocess.Popen([self.exe, "-shutdown"], creationflags=NO_WINDOW)
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not signed_in()[1] and not _steam_processes():
                return True
            time.sleep(0.4)
        self._note("Steam did not quit: ending it")
        for image in ("steam.exe", "steamwebhelper.exe"):
            subprocess.run(["taskkill", "/F", "/IM", image, "/T"], capture_output=True, creationflags=NO_WINDOW)
        time.sleep(1.5)
        return not _steam_processes()

    def sign_in_as(self, account):
        """Tells Steam who to sign in as, then starts it."""
        self._note(f"auto-login user = {account}; start steam.exe")
        if self.dry:
            return
        if winreg is not None:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                winreg.SetValueEx(key, "AutoLoginUser", 0, winreg.REG_SZ, account)
                winreg.SetValueEx(key, "RememberPassword", 0, winreg.REG_DWORD, 1)
        subprocess.Popen([self.exe], cwd=self.root, creationflags=NO_WINDOW)

    def start_steam(self):
        self._note("start steam.exe")
        if not self.dry:
            subprocess.Popen([self.exe], cwd=self.root, creationflags=NO_WINDOW)

    def show_game(self, appid):
        self._note(f"open the page of {appid}")
        if not self.dry:
            os.startfile(f"steam://nav/games/details/{appid}")

    def open_steam(self):
        self._note("open Steam window")
        if not self.dry:
            os.startfile("steam://open/main")


def _steam_processes():
    return [pid for pid, exe in _process_paths() if os.path.basename(exe).lower() in ("steam.exe", "steamwebhelper.exe")]


def wait_for_account(accountid, timeout=75, tick=0.5, sleep=time.sleep, state=signed_in):
    """Waits until Steam is running and signed in as accountid. True on success."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        user, running = state()
        if running and user == accountid:
            return True
        sleep(tick)
    return False
