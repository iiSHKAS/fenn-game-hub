"""The file picker and picture resizing, through winhelper.ps1 (Windows PowerShell). Both block, so
call them from a background thread."""

import hashlib
import json
import os
import subprocess

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "winhelper.ps1")
SIZES = {"portrait": (450, 600), "header": (920, 430), "hero": (856, 336)}      # the shapes Fenn shows

GAME_FILTER = "Games and shortcuts|*.exe;*.lnk;*.url;*.bat;*.cmd|All files|*.*"
PICTURE_FILTER = "Pictures and icons|*.png;*.jpg;*.jpeg;*.bmp;*.gif;*.ico;*.exe|All files|*.*"


def _call(request, timeout):
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-STA", "-ExecutionPolicy", "Bypass",
                               "-File", SCRIPT],
                              input=json.dumps(request).encode("utf-8"), capture_output=True, timeout=timeout,
                              creationflags=0x08000000)
        return json.loads(done.stdout.decode("utf-8-sig"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def pick_file(title, kinds):
    """The Windows "open file" window. The chosen path, or "" when it was closed."""
    return _call({"action": "pick", "title": title, "filter": kinds}, 900).get("path") or ""


def inspect(path):
    """{name, target, arguments} of a program or shortcut."""
    found = _call({"action": "inspect", "path": path}, 30)
    return {"name": found.get("name") or os.path.splitext(os.path.basename(path))[0],
            "target": found.get("target") or path, "arguments": found.get("arguments") or ""}


def make_covers(items):
    """items: [(key, {kind: source file})]. Writes each as a PNG of that kind's size. `key` must be a
    full path without extension. Returns {key: {kind: file written}}."""
    jobs, wanted = [], {}
    for key, sources in items:
        for kind, src in sources.items():
            out = f"{key}_{kind}.png"
            w, h = SIZES[kind]
            os.makedirs(os.path.dirname(out), exist_ok=True)
            jobs.append({"src": src, "out": out, "w": w, "h": h})
            wanted[out] = (key, kind)
    made = {}
    if jobs:
        for out in _call({"action": "covers", "jobs": jobs}, 180).get("done") or []:
            if out in wanted:
                key, kind = wanted[out]
                made.setdefault(key, {})[kind] = out
    return made


def save_icon(program, out, size=96):
    """A program's own icon as a PNG, transparency kept. True when it was written."""
    os.makedirs(os.path.dirname(out), exist_ok=True)
    job = {"src": program, "out": out, "w": size, "h": size, "raw": True}
    return out in (_call({"action": "covers", "jobs": [job]}, 60).get("done") or [])


def covers_from(picture, folder, appid):
    """All three covers of one chosen picture. A new name each time, so Fenn never shows an old one."""
    try:
        stamp = os.path.getmtime(picture)
    except OSError:
        return {}
    name = hashlib.md5(f"{appid}|{picture}|{stamp}".encode("utf-8", "replace")).hexdigest()[:16]
    key = os.path.join(folder, name)
    return make_covers([(key, {kind: picture for kind in SIZES})]).get(key, {})
