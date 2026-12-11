"""Everything that is drawn, after the approved "Game Launcher" design: the taskbar item, the hover
card and the panel (search + account button, poster grid, result rows, the switching screen).

Pictures (cover art, avatars) are Fenn images and cannot be clicked, so each clickable card is a
stack of layers: the picture(s), then a canvas over them that draws the text and shades and takes
the click (see ui.layers). A click's (x, y) on a canvas with several buttons is mapped back with
Canvas.hit().
"""

import hashlib
import math

import fenn
import model
import otherlib
import ui
from ui import Canvas

GAP = 12
BAR_H = 40
POSTER_COLS = 4
ROW_H = 56
HERO_H = 168
INPUT_H = 28                    # the native search box is about this tall; the account button matches it
INK = "#0A0A0C"                     # the shade over pictures


class Pal:
    """Colours of the current Fenn theme: neutral surfaces, a white accent, green / amber for state."""

    def __init__(self, dark):
        self.dark = dark
        self.text = "#F5F5F7" if dark else "#14161B"
        self.dim = "#9A9CA6" if dark else "#5A5F6B"
        self.faint = "#6E707A" if dark else "#8A8F9B"
        self.surface = "#FFFFFF0F" if dark else "#0000000A"
        self.surface2 = "#FFFFFF17" if dark else "#00000012"
        self.rim = "#FFFFFF1A" if dark else "#0000001A"
        self.accent = "#F5F5F7" if dark else "#14161B"      # buttons and focus
        self.ink = "#111216" if dark else "#FFFFFF"         # text on the accent
        self.green = "#3DDC84" if dark else "#1E9E55"
        self.amber = "#F5B83D" if dark else "#C77A00"
        self.red = "#FF7A7A" if dark else "#D33A3A"
        self.steam = "#66C0F4" if dark else "#1479BE"
        self.steam_bg = "#16202D" if dark else "#DCEBF7"
        self.ring = "#16171C" if dark else "#FFFFFF"        # the gap round a dot on a picture


# --- status ------------------------------------------------------------------------------------

def status(st):
    """(kind, text): what Steam is doing, for the footer, the tooltip and the taskbar item."""
    job = st["job"]
    if job:
        return "busy", job["title"]
    wait = st.get("launching")
    if wait and wait["until"] > st["now"] and str(st["running_app"]) != wait["appid"]:
        return "busy", "Starting " + wait["name"]
    game = st["lib"].games.get(str(st["running_app"])) if st["running_app"] else None
    if game:
        return "play", "Playing " + game["name"]
    if not st["steam_running"]:
        return "off", "Steam isn't running"
    cur = st["current"]
    if cur:
        return "on", "Signed in as " + cur["persona"]
    return "wait", "Steam is starting…"


def _dot(p, kind):
    return {"on": p.green, "play": p.green, "busy": p.amber, "wait": p.amber}.get(kind, p.faint)


def clock(seconds):
    seconds = max(0, int(seconds))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# --- small drawing pieces ----------------------------------------------------------------------

def _hue(name):
    h = int(hashlib.md5(name.encode("utf-8", "replace")).hexdigest()[:6], 16)
    base = ("#3A6EA5", "#6A4C93", "#B5546B", "#2E8B7A", "#B5832E", "#4C7A34", "#8A4B2D", "#3F51B5")
    return base[h % len(base)]


def _wrap2(text, size, width, bold):
    """text on at most two lines that fit width (the second one ellipsised)."""
    if ui.text_width(text, size, bold) <= width:
        return [text]
    first = ""
    words = text.split(" ")
    for i, word in enumerate(words):
        trial = (first + " " + word).strip()
        if ui.text_width(trial, size, bold) > width and first:
            return [first, ui.fit(" ".join(words[i:]), size, width, bold)]
        first = trial
    return [ui.fit(text, size, width, bold)]


def steam_mark(nodes, c, st, cx, cy, s, tw, th, disc=None):
    """Steam's own logo (the picture that ships with Steam) centred on (cx, cy), `s` points wide.
    A dark disc under it (drawn on `disc`, a canvas that sits below the picture) keeps it readable
    on a cover. Without the picture, the Steam glyph is drawn on `c`."""
    path = st["lib"].logo
    if path:
        if disc is not None:
            disc.circle(cx, cy, s / 2 + 2.5, fill="#0A0A0CB8")
        nodes.append(ui.place(fenn.image(path=path, width=s, height=s), cx - s / 2, cy - s / 2, s, s, tw, th))
    else:
        c.glyph(cx, cy, "steam-logo", size=s, color=st["pal"].steam)


def source_mark(nodes, c, st, source, cx, cy, s, tw, th, disc=None):
    """Where a game comes from: Steam's logo, the Epic launcher's icon (an "E" tile until it is
    saved), or a folder for a game added by path."""
    if source == otherlib.STEAM:
        return steam_mark(nodes, c, st, cx, cy, s, tw, th, disc)
    if disc is not None:
        disc.circle(cx, cy, s / 2 + 2.5, fill="#0A0A0CB8")
    if source == otherlib.EPIC and st["lib"].epic_logo:
        nodes.append(ui.place(fenn.image(path=st["lib"].epic_logo, width=s, height=s), cx - s / 2, cy - s / 2,
                              s, s, tw, th))
    elif source == otherlib.EPIC:
        c.rect(cx - s / 2, cy - s / 2, s, s, fill="#F5F5F7", radius=s * .22)
        c.text(cx, cy, "E", size=s * .72, color="#111216", anchor="center", bold=True)
    else:
        c.circle(cx, cy, s / 2, fill="#3A3D48")
        c.glyph(cx, cy, "folder", size=s * .68, color="#F5F5F7", fill=True)


def avatar(nodes, c, p, acct, cx, cy, r, total_w, total_h, ring=None):
    """An account's picture centred on (cx, cy): the image goes into `nodes`, a letter disc (when
    there is no picture) and the outline go on canvas `c`, which sits above."""
    if acct and acct.get("avatar"):
        nodes.append(ui.place(fenn.image(path=acct["avatar"], width=r * 2, height=r * 2, rounding=r),
                              cx - r, cy - r, r * 2, r * 2, total_w, total_h))
    else:
        c.circle(cx, cy, r, fill=ui.mix(_hue(acct["persona"] if acct else "?"), "#FFFFFF", .15))
        c.text(cx, cy, (acct["persona"][:1] if acct else "?").upper(), size=r * .95, color="#14110A",
               anchor="center", bold=True)
    if ring:
        c.circle(cx, cy, r + .6, stroke=ring, width=1.5)


def keycap(c, p, right, cy, label, solid=False):
    w = max(20, ui.text_width(label, 10, True) + 14)
    x = right - w
    c.rect(x, cy - 10, w, 20, fill=p.accent if solid else p.surface2, radius=6)
    if not solid:
        c.rect(x + .5, cy - 9.5, w - 1, 19, radius=5.5, stroke=p.rim, width=1)
    c.text(x + w / 2, cy, label, size=10, color=p.ink if solid else p.dim, anchor="center", bold=True)
    return x


def section_canvas(st, left, right="", W=None):
    p, W = st["pal"], W or st["W"]
    c = Canvas(W, 18)
    c.text(2, 9, left, size=10.5, color=p.dim, bold=True)
    if right:
        c.text(W - 2, 9, right, size=11, color=p.dim, anchor="end")
    return c


def footer_canvas(st, hint=True):
    """The line under the panel: a status dot with what Steam is doing, and a hint."""
    p, W = st["pal"], st["W"]
    kind, label = status(st)
    if kind == "on" and st["current"]:
        label = "Steam ready · " + st["current"]["persona"]
    c = Canvas(W, 34)
    c.rect(0, 0, W, 1, fill=p.rim)
    dot = _dot(p, kind)
    c.circle(8, 21, 6.5, fill=ui.alpha(dot, 0x2A))
    c.circle(8, 21, 3.5, fill=dot)
    right = W - 4
    if hint and kind != "busy":
        c.text(right, 21, "play", size=11.5, color=p.dim, anchor="end")
        right = keycap(c, p, right - ui.text_width("play", 11.5) - 6, 21, "Enter") - 0
    c.text(21, 21, ui.fit(label, 11.5, right - 21 - 12), size=11.5, color=p.dim)
    return c


# --- the account button and the account list ------------------------------------------------------

def _effective(st):
    """The account the button shows: the chosen one; in Auto, who is signed in (else the first)."""
    lib = st["lib"]
    chosen = lib.account(st["mode"]) if st["mode"] != model.AUTO else None
    return chosen or st["current"] or (lib.accounts[0] if lib.accounts else None), chosen


def account_button(st, bw=132, h=None):
    """A drop-down as tall as the search box next to it: picture, name, arrow."""
    p, h = st["pal"], h or INPUT_H
    acct, chosen = _effective(st)
    opened = st["picker"] and not st["pick_for"]
    r = 8
    c = Canvas(bw, h)
    c.rect(0, 0, bw, h, fill=p.surface2 if opened else p.surface, radius=r)
    c.rect(.5, .5, bw - 1, h - 1, radius=r - .5, stroke=p.accent if opened else p.rim, width=1.2 if opened else 1)
    nodes = [c.node()]
    over = Canvas(bw, h)
    if acct:
        avatar(nodes, over, p, acct, 18, h / 2, 10, bw, h)
    else:
        over.glyph(18, h / 2, "steam-logo", size=18, color=p.dim)
    name = chosen["persona"] if chosen else "Auto"
    right = bw - 28
    over.text(34, h / 2, ui.fit(name, 12.5, right - 34, True), size=12.5, color=p.text, bold=True)
    over.glyph(bw - 14, h / 2, "caret-up" if opened else "caret-down", size=12, color=p.dim)
    nodes.append(over.node(id="acct", tooltip="Choose the account games start with"))
    return ui.layers(h, *nodes)


def account_row(st, index, acct, W, selected):
    """One line of the account list (acct None: Auto; index -1)."""
    p, H = st["pal"], ROW_H
    active = bool(acct and st["current"] and st["current"]["accountid"] == acct["accountid"])
    bg = Canvas(W, H)
    if selected:
        bg.rect(0, 0, W, H, fill=p.surface2, radius=12)
    nodes = [bg.node()]
    c = Canvas(W, H)
    if acct is None:
        c.circle(26, 28, 18, fill=p.surface2)
        c.glyph(26, 28, "sparkle", size=20, color=p.text, fill=True)
    else:
        avatar(nodes, c, p, acct, 26, 28, 18, W, H, ring=p.rim)
    name = "Auto" if acct is None else acct["persona"]
    sub = "Each game starts with the account that played it last" if acct is None else acct["account"]
    c.text(54, 21, ui.fit(name, 14, W - 54 - 110, True), size=14, color=p.text, bold=True)
    c.text(54, 39, ui.fit(sub, 11.5, W - 54 - 40), size=11.5, color=p.dim)
    right = W - 14
    if selected:
        c.circle(right - 8, 28, 9, fill=p.accent)
        c.glyph(right - 8, 28, "check", size=11, color=p.ink)
        right -= 26
    if active:
        c.circle(right - 3.5, 28, 3.5, fill=p.green)
        c.text(right - 12, 28, "Signed in", size=11, color=p.green, anchor="end", bold=True)
    nodes.append(c.node(id=f"a:{index}", tooltip="Play as " + name))
    return ui.layers(H, *nodes)


def account_list(st, W, tail=()):
    """The global choice: Auto, or one account for every game."""
    lib, p = st["lib"], st["pal"]
    parts = [section_canvas(st, "STEAM ACCOUNT", "Games start with…", W).node()]
    mode = st["mode"]
    rows = [account_row(st, -1, None, W, mode == model.AUTO)]
    for i, a in enumerate(lib.accounts):
        rows.append(account_row(st, i, a, W, mode != model.AUTO and mode.lower() == a["account"].lower()))
    parts.append(fenn.column(rows + list(tail), gap=2, scroll=True, id="accts"))
    return fenn.column(parts, gap=8)


def menu_action(W, x):
    """A click on a row of a game's account menu: the round play button at the right, or the row."""
    return "play" if x >= W - 56 else "choose"


def game_menu_row(st, game, idx, acct, W, selected):
    """acct None: the Auto row (idx -1). Shows that account's own hours in this game."""
    lib, p, H = st["lib"], st["pal"], ROW_H
    bg = Canvas(W, H)
    if selected:
        bg.rect(0, 0, W, H, fill=p.surface2, radius=12)
    nodes = [bg.node()]
    c = Canvas(W, H)
    if acct is None:
        c.circle(26, 28, 18, fill=p.surface2)
        c.glyph(26, 28, "sparkle", size=20, color=p.text, fill=True)
        best = lib.best_account(game["appid"])
        name = "Auto"
        sub = f"The account that played it last: {best['persona']}" if best else "The account that played it last"
    else:
        avatar(nodes, c, p, acct, 26, 28, 18, W, H, ring=p.rim)
        name = acct["persona"]
        last, mins = lib.played(game["appid"], acct["accountid"])
        sub = (model.playtime(mins) + " played" + (" · " + model.ago(last, st["now"]) if last else "")) if (mins or last) else "Never played with this account"
        if acct["account"].lower() != acct["persona"].lower():       # two accounts can share a display name
            sub = acct["account"] + " · " + sub
    c.text(54, 21, ui.fit(name, 14, W - 54 - 110, True), size=14, color=p.text, bold=True)
    c.text(54, 39, ui.fit(sub, 11.5, W - 54 - 70), size=11.5, color=p.dim)
    right = W - 12 - 28
    c.circle(W - 28, 28, 14, fill=p.surface2)
    c.glyph(W - 27, 28, "play", size=13, color=p.text, fill=True)
    if selected:
        c.circle(right - 22, 28, 9, fill=p.accent)
        c.glyph(right - 22, 28, "check", size=11, color=p.ink)
    nodes.append(c.node(id=f"gm:{idx}", tooltip=("Always play with " + name) if acct else "Use whoever played it last"))
    return ui.layers(H, *nodes)


def option_row(st, id_, icon, title, sub, W):
    p, H = st["pal"], 48
    c = Canvas(W, H)
    c.circle(26, H / 2, 16, fill=p.surface2)
    c.glyph(26, H / 2, icon, size=16, color=p.text)
    c.text(54, H / 2 - 8, ui.fit(title, 13.5, W - 54 - 16, True), size=13.5, color=p.text, bold=True)
    c.text(54, H / 2 + 10, ui.fit(sub, 11, W - 54 - 16), size=11, color=p.dim)
    return c.node(id=id_, tooltip=title)


def game_options(st, game, W):
    """The rows under the accounts: the picture, and for a game added by path its file and name."""
    lib = st["lib"]
    source = game.get("source", otherlib.STEAM)
    rows = []
    if source != otherlib.STEAM:
        rows.append(option_row(st, "opt:play", "play", "Play", lib.source_label(source), W))
    rows.append(option_row(st, "opt:art", "image", "Choose a picture…", "A cover, an icon (.ico) or a program's icon", W))
    if lib.covers.get(game["appid"]):
        rows.append(option_row(st, "opt:artx", "arrow-counter-clockwise", "Use the original picture",
                               "Removes the picture you chose", W))
    if source == otherlib.CUSTOM:
        rows.append(option_row(st, "opt:path", "file-arrow-up", "Change the file…", game["path"], W))
    if game.get("folder"):
        rows.append(option_row(st, "opt:folder", "folder-open", "Open the folder", game["folder"], W))
    if source == otherlib.CUSTOM:
        rows.append(section_canvas(st, "NAME", "Press Enter to save", W).node())
        rows.append(fenn.text_input("ren", game["name"], hint="Game name", width=W))
        rows.append(option_row(st, "opt:remove", "trash", "Remove from Game Hub", "The game's files are not touched", W))
    return rows


def game_menu(st, W, tail=()):
    """One game: which account starts it (Steam), its picture, and its file (added by path)."""
    lib, p = st["lib"], st["pal"]
    game = lib.games.get(st["pick_for"])
    head = Canvas(W, 62)
    head.rect(0, 0, W, 62, fill=p.surface, radius=14)
    nodes = [head.node()]
    over = Canvas(W, 62)
    pic = lib.art.get(game["appid"], {}).get("portrait") or lib.art.get(game["appid"], {}).get("header")
    if pic:
        nodes.append(ui.place(fenn.image(path=pic, width=34, height=46, rounding=7), 10, 8, 34, 46, W, 62))
    over.text(56, 21, ui.fit(game["name"], 14, W - 56 - 60, True), size=14, color=p.text, bold=True)
    source = game.get("source", otherlib.STEAM)
    accounts = lib.accounts if source == otherlib.STEAM else []
    over.text(56, 41, "Pick the account this game starts with" if accounts else lib.source_label(source),
              size=11.5, color=p.dim)
    over.glyph(W - 26, 31, "x", size=15, color=p.faint)
    nodes.append(over.node(id="gmx", tooltip="Back"))
    rows = []
    if accounts:
        pin = lib.pinned(game["appid"])
        rows.append(game_menu_row(st, game, -1, None, W, not pin))
        for i, a in enumerate(accounts):
            rows.append(game_menu_row(st, game, i, a, W, bool(pin) and pin["accountid"] == a["accountid"]))
    rows += game_options(st, game, W)
    return fenn.column([ui.layers(62, *nodes), fenn.column(rows + list(tail), gap=2, scroll=True, id="accts")], gap=8)


# --- banner (confirmation, messages, a pending switch) ---------------------------------------------

BANNER_H = 54


def banner_canvas(st):
    """The strip over the panel, or None when there is nothing to say."""
    p, W = st["pal"], st["W"]
    confirm, flash = st["confirm"], st["flash"]
    c = Canvas(W, BANNER_H)

    def box(color, a=0x1C):
        c.rect(0, 0, W, BANNER_H, fill=ui.alpha(color, a), radius=14)
        c.rect(.5, .5, W - 1, BANNER_H - 1, radius=13.5, stroke=ui.alpha(color, 0x70), width=1)

    def pill(x, w, label, fill, ink, action):
        c.rect(x, 11, w, 32, fill=fill, radius=16)
        c.text(x + w / 2, 27, label, size=11.5, color=ink, anchor="center", bold=True)
        c.region(x, 11, w, 32, action)

    if confirm:
        box(p.amber)
        c.glyph(24, 27, "warning", size=20, color=p.amber, fill=True)
        c.text(46, 20, ui.fit(confirm["title"], 12.5, W - 46 - 210, True), size=12.5, color=p.text, bold=True)
        c.text(46, 38, ui.fit(confirm["sub"], 11, W - 46 - 210), size=11, color=p.dim)
        pill(W - 12 - 112, 112, "Close & switch", p.amber, "#241700", "confirm_yes")
        pill(W - 12 - 112 - 8 - 66, 66, "Cancel", p.surface2, p.text, "confirm_no")
        return c
    if flash and flash[2] > st["now"]:
        kind, text = flash[0], flash[1]
        color = {"ok": p.green, "error": p.red}.get(kind, p.text)
        box(color)
        c.glyph(24, 27, {"ok": "check-circle", "error": "warning-circle"}.get(kind, "info"), size=20, color=color, fill=True)
        c.text(46, 27, ui.fit(text, 12.5, W - 46 - 16, True), size=12.5, color=p.text, bold=True)
        c.region(0, 0, W, BANNER_H, "dismiss")
        return c
    mode, cur = st["mode"], st["current"]
    chosen = st["lib"].account(mode) if mode != model.AUTO else None
    if chosen and st["steam_running"] and not (cur and cur["accountid"] == chosen["accountid"]):
        box(p.text, 0x0E)
        c.glyph(24, 27, "user-switch", size=20, color=p.text)
        c.text(46, 20, ui.fit(f"Playing as {chosen['persona']}", 12.5, W - 46 - 130, True), size=12.5, color=p.text, bold=True)
        who = cur["persona"] if cur else "nobody"
        c.text(46, 38, ui.fit(f"Signed in as {who}. Games switch first.", 11, W - 46 - 130), size=11, color=p.dim)
        pill(W - 12 - 96, 96, "Switch now", p.accent, p.ink, "switch_now")
        return c
    return None


# --- games -------------------------------------------------------------------------------------

def art_background(st, card, w, h, r, wide=False):
    """The picture of a game cropped to w x h: (nodes below the overlay, True if it is a real picture)."""
    art = card["art"]
    key = ("hero", "header", "portrait") if wide else ("portrait",)
    pic = next((art[k] for k in key if art.get(k)), None)
    if pic:
        return [fenn.image(path=pic, width=w, height=h, rounding=r)], True
    bg = Canvas(w, h)
    base = _hue(card["name"])
    ui.gradient_rrect(bg, 0, 0, w, h, r, ((0, ui.mix(base, "#FFFFFF", .12)), (1, ui.mix(base, "#0B0F16", .65))),
                      steps=24 if wide else 12, vertical=not wide)
    if wide:
        bg.text(w - 80, h / 2, card["name"][:1].upper(), size=h * .8, color="#FFFFFF16", anchor="center", bold=True)
    else:
        bg.text(w / 2, h * .4, card["name"][:1].upper(), size=min(w, h) * .42, color="#FFFFFFCC", anchor="center", bold=True)
    nodes = [bg.node()]
    if not wide and art.get("header"):
        hh = round(w * 215 / 460)
        nodes.append(ui.place(fenn.image(path=art["header"], width=w, height=hh, rounding=0), 0, (h - hh) / 2 - 18, w, hh, w, h))
    return nodes, False


def poster_size(W):
    pw = round((W - GAP * (POSTER_COLS - 1)) / POSTER_COLS, 1)
    return pw, round(pw * 4 / 3)


def poster_chip(pw, wide=True):
    """x, y, w, h of the pill at the top right (a button): the account's picture and an arrow, or
    three dots for a game without accounts."""
    return pw - 6 - 40, 6, 40, 24


def poster_action(pw, x, y, wide=True):
    """What a click at (x, y) on a poster means: "pick" (the account pill) or "play"."""
    cx, cy, cw, ch = poster_chip(pw)
    return "pick" if cx - 4 <= x <= cx + cw + 4 and y <= cy + ch + 4 else "play"


def poster(st, card, pw, ph, focus=False):
    p, r = st["pal"], 12
    nodes, _ = art_background(st, card, pw, ph, r)
    acct = card["account"]
    under = Canvas(pw, ph)
    under.circle(18, 18, 13, fill="#0A0A0CB8")                         # the store logo's disc
    cx0, cy0, cw, ch = poster_chip(pw)
    under.rect(cx0, cy0, cw, ch, fill="#0A0A0CC0", radius=12)
    nodes.append(under.node())
    c = Canvas(pw, ph)
    source_mark(nodes, c, st, card["source"], 18, 18, 16, pw, ph)
    if not acct:
        c.glyph(cx0 + cw / 2, cy0 + 12, "dots-three", size=18, color="#E6E8EE")
    else:
        avatar(nodes, c, p, acct, cx0 + 13, cy0 + 12, 9, pw, ph, ring="#FFFFFFE6" if card["pinned"] else None)
        c.glyph(cx0 + cw - 11, cy0 + 12, "caret-down", size=11, color="#E6E8EE")
    if card["dim"]:
        c.rrect(0, 0, pw, ph, r, "#0A0C10A6")
    ui.band_fill(c, 0, ph * .38, pw, ph * .62, True, INK, 0, 240, steps=7, radii=(0, 0, r, r))
    if not card["running"]:
        cx, cy = pw / 2, ph * .4
        if focus:
            c.circle(cx, cy, 21, fill="#F5F5F7")
            c.glyph(cx + 1.5, cy, "play", size=17, color="#111216", fill=True)
        else:
            c.circle(cx, cy, 17, fill="#0A0A0C99")
            c.circle(cx, cy, 16, stroke="#FFFFFFB0", width=1.5)
            c.glyph(cx + 1, cy, "play", size=14, color="#FFFFFF", fill=True)
    lines = _wrap2(card["name"], 11.5, pw - 16, True)
    for i, line in enumerate(lines):
        c.text(8, ph - 28 - 14 * (len(lines) - 1 - i), line, size=11.5, color="#FFFFFF", bold=True)
    my = ph - 12
    if card["running"]:
        c.circle(11, my, 3, fill=p.green)
        c.text(18, my, "Playing", size=10, color=p.green, bold=True)
    elif card["missing"]:
        c.text(8, my, "File missing", size=10, color=p.amber, bold=True)
    elif not card["ready"]:
        c.text(8, my, "Updating…", size=10, color=p.amber, bold=True)
    elif card["mins"]:
        hours = model.playtime(card["mins"])
        c.text(8, my, hours, size=10, color="#E6E8EE", bold=True)
        when = model.ago(card["last"], st["now"]) if card["last"] else ""
        if when and ui.text_width(hours, 10, True) + ui.text_width(when, 9.5) + 22 < pw:
            c.text(pw - 8, my, when, size=9.5, color="#A9ACB6", anchor="end")
    else:
        c.text(8, my, "Not played", size=10, color="#A9ACB6")
    if card["running"]:
        c.rect(1.25, 1.25, pw - 2.5, ph - 2.5, radius=r - 1, stroke=p.green, width=2.5)
    elif focus:
        c.rect(1, 1, pw - 2, ph - 2, radius=r - 1, stroke="#F5F5F7", width=2)
    else:
        c.rect(.5, .5, pw - 1, ph - 1, radius=r - .5, stroke="#FFFFFF1F", width=1)
    who = "\nClick the three dots for its picture and options"
    if card["source"] == otherlib.EPIC and st["lib"].epic_user:
        who = f"\nEpic account: {st['lib'].epic_user}" + who
    if acct:
        who = f"\nStarts with {acct['persona']}" + (" (your choice)" if card["pinned"] else "") + "\nClick the picture and arrow at the top to change the account"
    nodes.append(c.node(id=f"g:{card['appid']}", tooltip=card["name"] + "\n" + model.meta(card, st["now"]) + who))
    return ui.layers(ph, *nodes)


def empty_card(st, W, title, sub):
    p = st["pal"]
    c = Canvas(W, 150)
    c.rect(0, 0, W, 150, fill=p.surface, radius=16)
    c.rect(.5, .5, W - 1, 149, radius=15.5, stroke=p.rim, width=1)
    c.glyph(W / 2, 52, "game-controller", size=34, color=p.faint)
    c.text(W / 2, 90, title, size=13.5, color=p.text, anchor="center", bold=True)
    c.text(W / 2, 112, ui.fit(sub, 11, W - 40), size=11, color=p.dim, anchor="center")
    return c.node()


def row_action(W, x):
    """A click on a search row: the account picture at the right opens the account menu."""
    return "pick" if x >= W - 66 else "play"


def result_row(st, card, W, first, query):
    """One search result: cover, the name with the match marked, hours played, and the account."""
    p, H = st["pal"], ROW_H
    bg = Canvas(W, H)
    if first:
        bg.rect(0, 0, W, H, fill=p.surface2, radius=12)
    nodes = [bg.node()]
    pic = card["art"].get("portrait") or card["art"].get("header")
    tw, th = 34, 46
    if pic:
        nodes.append(ui.place(fenn.image(path=pic, width=tw, height=th, rounding=7), 8, (H - th) / 2, tw, th, W, H))
    c = Canvas(W, H)
    if not pic:
        c.rect(8, (H - th) / 2, tw, th, fill=ui.mix(_hue(card["name"]), "#000000", .3), radius=7)
        c.text(8 + tw / 2, H / 2, card["name"][:1].upper(), size=16, color="#FFFFFFCC", anchor="center", bold=True)
    name, acct = card["name"], card["account"]
    pill = Canvas(W, H)
    pill.rect(W - 62, H / 2 - 15, 54, 30, fill=p.surface2, radius=15)
    pill.rect(W - 61.5, H / 2 - 14.5, 53, 29, radius=14.5, stroke=p.accent if card["pinned"] else p.rim, width=1)
    nodes.insert(1, pill.node())
    if acct:
        avatar(nodes, c, p, acct, W - 62 + 17, H / 2, 11, W, H)
        c.glyph(W - 20, H / 2, "caret-down", size=12, color=p.dim)
    else:
        c.glyph(W - 35, H / 2, "dots-three", size=20, color=p.dim)
    right = W - 62 - 10
    if first:
        right = keycap(c, p, right, H / 2, "Enter", solid=True) - 8
    else:
        ago = model.ago(card["last"], st["now"]) if card["last"] else ""
        if ago:
            c.text(right, H / 2, ago, size=11.5, color=p.dim, anchor="end")
            right -= ui.text_width(ago, 11.5) + 8
    avail = right - 54 - 6
    shown = ui.fit(name, 14, avail, True)
    i = shown.lower().find(query.lower()) if query else -1
    if i >= 0 and i + len(query) <= len(shown.rstrip("…")):
        x0 = 54 + ui.text_width(shown[:i], 14, True)
        c.rect(x0 - 1, H / 2 - 18, ui.text_width(shown[i:i + len(query)], 14, True) + 2, 20, fill=ui.alpha(p.text, 0x33), radius=3)
    c.text(54, H / 2 - 8, shown, size=14, color=p.text, bold=True)
    source_mark(nodes, c, st, card["source"], 61, H / 2 + 11, 12, W, H)
    sub = model.playtime(card["mins"]) + (" played" if card["mins"] else "")
    if acct:
        sub += " · " + ("your pick " if card["pinned"] else "as ") + acct["persona"]
    elif card["source"] == otherlib.EPIC and st["lib"].epic_user:
        sub += " · as " + st["lib"].epic_user
    c.text(74, H / 2 + 11, ui.fit(sub, 11.5, avail - 20), size=11.5, color=p.dim)
    if card["running"]:
        c.circle(W - 14, 12, 4, fill=p.green)
    nodes.append(c.node(id=f"g:{card['appid']}", tooltip=f"Play {name}\nClick the button at the right for " + ("the account and picture" if acct else "options")))
    return ui.layers(H, *nodes)


def result_actions(st, first, W):
    p = st["pal"]
    c = Canvas(W, 74)
    c.rect(0, 0, W, 1, fill=p.rim)
    if first["source"] == otherlib.STEAM:
        rows = (("users", f"Choose the account for {first['name']}", "other", "caret-right"),
                ("arrow-square-out", "Open in Steam", "steam", None))
    else:
        rows = (("sliders", f"Options for {first['name']}", "other", "caret-right"),
                ("folder-open", "Open the folder", "folder", None))
    for i, (icon, label, action, tail) in enumerate(rows):
        y = 8 + i * 34
        c.glyph(22, y + 16, icon, size=16, color=p.faint)
        c.text(40, y + 16, ui.fit(label, 12.5, W - 40 - 40), size=12.5, color=p.text)
        if tail:
            c.glyph(W - 20, y + 16, tail, size=14, color=p.faint)
        c.region(0, y, W, 32, action)
    return c


def add_poster(st, pw, ph):
    """The last tile of the grid: add a game by choosing its file."""
    p, r = st["pal"], 12
    c = Canvas(pw, ph)
    c.rect(0, 0, pw, ph, fill=p.surface, radius=r)
    c.rect(.5, .5, pw - 1, ph - 1, radius=r - .5, stroke=p.rim, width=1)
    c.circle(pw / 2, ph * .42, 18, fill=p.surface2)
    c.glyph(pw / 2, ph * .42, "plus", size=18, color=p.text)
    c.text(pw / 2, ph * .42 + 36, "Add game", size=11.5, color=p.dim, anchor="center", bold=True)
    return c.node(id="add", tooltip="Add a game by choosing its program or shortcut")


def library_column(st, cards, W, tail=()):
    p = st["pal"]
    query = st["query"].strip()
    children = []
    if not cards:
        if query:
            children.append(empty_card(st, W, "No games match", f"Nothing called “{query}”."))
        else:
            children.append(empty_card(st, W, "No installed games", "Steam and Epic games appear here."))
            children.append(add_poster(st, *poster_size(W)))
        return fenn.column(children + list(tail), gap=GAP)
    if query:
        children.append(section_canvas(st, f"{len(cards)} RESULT{'S' if len(cards) != 1 else ''}", "Enter plays the first one", W).node())
        rows = [result_row(st, card, W, i == 0, query) for i, card in enumerate(cards)]
        children.append(fenn.column(rows, gap=2))
        children.append(result_actions(st, cards[0], W).node(id="act"))
        return fenn.column(children + list(tail), gap=8, scroll=True, id="lib")
    children.append(section_canvas(st, "JUMP IN", "Top right of a game: account and picture", W).node())
    pw, ph = poster_size(W)
    tiles = [poster(st, c, pw, ph, focus=(i == 0)) for i, c in enumerate(cards)] + [add_poster(st, pw, ph)]
    for i in range(0, len(tiles), POSTER_COLS):
        row = tiles[i:i + POSTER_COLS]
        children.append(fenn.row(row, gap=GAP))
    return fenn.column(children + list(tail), gap=GAP - 2, scroll=True, id="lib")


# --- the switching screen ---------------------------------------------------------------------

def _past(step):
    for a, b in (("Closing", "Closed"), ("Signing in", "Signed in"), ("Starting", "Started")):
        if step.startswith(a):
            return b + step[len(a):]
    return step


def _step_note(step, job):
    if step.startswith("Closing Steam") and job.get("from"):
        return f"Was signed in as {job['from']['persona']}"
    if step.startswith("Signing in"):
        return "Steam restarts to switch accounts"
    if step.startswith("Starting"):
        return "Almost there"
    return ""


def _ease(t):
    """0..1 in, fast then settling (ease out)."""
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def job_progress(job, now):
    """How far the bar is, 0..1. It keeps creeping while a step takes its time (never reaching the
    step's end), and glides, not jumps, when the step is done."""
    n = max(1, len(job["steps"]))
    elapsed = max(0.0, now - job.get("since", now))
    target = (job["step"] + .92 * (1 - math.exp(-elapsed / 4.0))) / n
    start = job.get("from_frac")
    if start is not None and elapsed < .5:
        target = start + (max(target, start) - start) * _ease(elapsed / .5)
    elif start is not None:
        target = max(target, start)
    return min(1.0, target)


def spinner(c, p, cx, cy, r, now, width=2.8):
    """A comet running round a faint ring: the tail fades, and grows and shrinks as it goes. Drawn
    from the clock alone, so it stays even however the frames fall."""
    c.circle(cx, cy, r, stroke="#FFFFFF1F" if p.dark else "#0000001F", width=width)
    head = (now * 340) % 360
    length = 190 + 70 * math.sin(now * 3.4)
    layers = 16                     # arcs that all end at the head, each a bit longer: no joints to show
    for i in range(1, layers + 1):
        start = (head - length * i / layers) % 360
        c.arc(cx, cy, r, start, start + length * i / layers, color=ui.alpha(p.accent, 0x24), width=width)
    a = math.radians(head)
    x, y = cx + r * math.sin(a), cy - r * math.cos(a)
    c.circle(x, y, width * 1.15, fill=ui.alpha(p.accent, 0x38))
    c.circle(x, y, width / 2, fill=p.accent)


def job_hero(st, job, W):
    p, H, r = st["pal"], HERO_H, 16
    game, acct = job.get("game"), job["account"]
    if game:
        card = {"name": game["name"], "art": st["lib"].art.get(game["appid"], {})}
    else:
        card = {"name": acct["persona"], "art": {}}
    nodes, _ = art_background(st, card, W, H, r, wide=True)
    shade = Canvas(W, H)                        # under the account pictures, so they stay bright
    ui.band_fill(shade, 0, 0, W, H, False, INK, 235, 50, steps=30, radii=(r, r, r, r))
    nodes.append(shade.node())
    c = Canvas(W, H)
    c.text(18, 24, "STARTING" if game else "SWITCHING", size=10.5, color="#C8CAD2", bold=True)
    c.text(18, 56, ui.fit(game["name"] if game else f"Account {acct['persona']}", 26, W - 36, True), size=26, color="#FFFFFF", bold=True)
    src = job.get("from")
    x = 18
    if src and src["accountid"] != acct["accountid"]:
        avatar(nodes, c, p, src, x + 11, 92, 11, W, H)
        c.glyph(x + 34, 92, "caret-right", size=13, color="#B9BBC4")
        x += 46
    avatar(nodes, c, p, acct, x + 11, 92, 11, W, H)
    x += 30
    tail = ""
    if game:
        lib = st["lib"]
        pin, best = lib.pinned(game["appid"]), lib.best_account(game["appid"])
        if pin and pin["accountid"] == acct["accountid"]:
            tail = ", your pick for this game"
        elif st["mode"] == model.AUTO and best and best["accountid"] == acct["accountid"]:
            tail = ", the account that played it last"
    lead = "Switching to " if src and src["accountid"] != acct["accountid"] else "Signed in as "
    c.text(x, 92, lead, size=12.5, color="#D8D9DE")
    x += ui.text_width(lead, 12.5)
    c.text(x, 92, acct["persona"], size=12.5, color="#FFFFFF", bold=True)
    x += ui.text_width(acct["persona"], 12.5, True)
    if tail:
        c.text(x, 92, ui.fit(tail, 12.5, W - 18 - x), size=12.5, color="#D8D9DE")
    filled = max(4, (W - 36) * job_progress(job, st["now"]))
    c.rect(18, H - 20, W - 36, 4, fill="#FFFFFF2E", radius=2)
    c.rect(18, H - 20, filled, 4, fill="#F5F5F7", radius=2)
    glow = .5 + .5 * math.sin(st["now"] * 5)                          # a light breathing at the tip
    c.circle(18 + filled - 2, H - 18, 4.5 + 2.5 * glow, fill="#FFFFFF30")
    c.circle(18 + filled - 2, H - 18, 3, fill="#FFFFFF")
    c.rect(.5, .5, W - 1, H - 1, radius=r - .5, stroke="#FFFFFF1F", width=1)
    nodes.append(c.node())
    return ui.layers(H, *nodes)


def job_steps(st, job, W):
    p = st["pal"]
    steps, cur = job["steps"], job["step"]
    rowh = 38
    c = Canvas(W, rowh * len(steps))
    since = st["now"] - job.get("since", 0)
    for i, step in enumerate(steps):
        y = i * rowh + 19
        if i < cur:
            t = since / .4 if i == cur - 1 else 1                       # the newest check pops in
            if t < 1:
                c.circle(17, y, 11 + 8 * _ease(t), stroke=ui.alpha(p.green, int(150 * (1 - _ease(t)))), width=2)
            size = _ease(t * 1.4)
            c.circle(17, y, 4 + 7 * size, fill=p.green)
            c.glyph(17, y, "check", size=max(1, 13 * size), color="#0B1F12")
            c.text(40, y - (7 if _step_note(step, job) else 0), _past(step), size=13.5, color=p.dim)
            note = _step_note(step, job)
            if note and not step.startswith("Signing") and not step.startswith("Starting"):
                c.text(40, y + 9, ui.fit(note, 11.5, W - 60), size=11.5, color=p.faint)
        elif i == cur:
            spinner(c, p, 17, y, 10, st["now"])
            c.text(40, y - 7, ui.fit(step, 13.5, W - 60, True), size=13.5, color=p.text, bold=True)
            c.text(40, y + 9, ui.fit(_step_note(step, job), 11.5, W - 60), size=11.5, color=p.dim)
        else:
            c.circle(17, y, 10, stroke=p.rim, width=2)
            c.text(40, y, ui.fit(step, 13.5, W - 60), size=13.5, color=p.faint)
    return c


def job_buttons(st, W):
    p = st["pal"]
    c = Canvas(W, 44)
    bw = (W - 8) / 2
    for i, (label, action) in enumerate((("Cancel", "cancel"), ("Hide", "hide"))):
        x = i * (bw + 8)
        c.rect(x, 0, bw, 44, fill=p.surface, radius=12)
        c.rect(x + .5, .5, bw - 1, 43, radius=11.5, stroke=p.rim, width=1)
        c.text(x + bw / 2, 22, label, size=13.5, color=p.text, anchor="center", bold=True)
        c.region(x, 0, bw, 44, action)
    return c


def job_view(st):
    W, job = st["W"], st["job"]
    steps = job_steps(st, job, W)
    return fenn.column([job_hero(st, job, W), steps.node(), job_buttons(st, W).node(id="job"),
                        footer_canvas(st, hint=False).node()], gap=GAP)


# --- panel -------------------------------------------------------------------------------------

def popup_view(st):
    W = st["W"]
    if st["job"]:
        return job_view(st)
    cards = st["lib"].cards(st["mode"], st["query"], st["current"], st["running_app"])
    parts = []
    banner = banner_canvas(st)
    if banner:
        parts.append(banner.node(id="banner"))
    bw = 132
    search = fenn.text_input("q", st["query"], hint="Type to search, Enter to play", width=W - bw - 8, live=True)
    if st["lib"].accounts:
        parts.append(fenn.row([search, account_button(st, bw)], gap=8))
    else:
        parts.append(fenn.text_input("q", st["query"], hint="Type to search, Enter to play", width=W, live=True))
    # the footer goes inside the scrolling body: Fenn sizes a scrolling column to all the space that
    # is left, so anything placed after it would fall outside the panel
    footer = [footer_canvas(st, hint=bool(cards) and not st["picker"]).node()]
    if st["pick_for"] and st["pick_for"] in st["lib"].games:
        parts.append(game_menu(st, W, footer))
    elif st["picker"] and st["lib"].accounts:
        parts.append(account_list(st, W, footer))
    else:
        parts.append(library_column(st, cards, W, footer))
    return fenn.column(parts, gap=GAP)


# --- hover card --------------------------------------------------------------------------------

def mini_poster(st, card, w, h):
    """A recent game in the hover card: cover, a play button, the name and the hours played."""
    p, r = st["pal"], 10
    nodes, _ = art_background(st, card, w, h, r)
    c = Canvas(w, h)
    ui.band_fill(c, 0, h * .38, w, h * .62, True, INK, 0, 236, steps=6, radii=(0, 0, r, r))
    cx, cy = w / 2, h * .36
    c.circle(cx, cy, 15, fill="#0A0A0C99")
    c.circle(cx, cy, 13, fill="#F5F5F7")
    c.glyph(cx + 1, cy, "play", size=12, color="#111216", fill=True)
    lines = _wrap2(card["name"], 10, w - 12, True)
    for i, line in enumerate(lines):
        c.text(6, h - 24 - 12 * (len(lines) - 1 - i), line, size=10, color="#FFFFFF", bold=True)
    if card["running"]:
        c.text(6, h - 10, "Playing", size=9.5, color=p.green, bold=True)
    elif card["mins"]:
        c.text(6, h - 10, model.playtime(card["mins"]), size=9.5, color="#C8CAD2", bold=True)
    c.rect(.5, .5, w - 1, h - 1, radius=r - .5, stroke="#FFFFFF1A", width=1)
    nodes.append(c.node(id=f"pg:{card['appid']}", tooltip="Play " + card["name"]))
    return ui.layers(h, *nodes)


def _chip(c, x, cy, icon, label, size=11):
    """A small rounded tag with an icon and a word on a picture; returns its right edge."""
    w = 12 + 15 + ui.text_width(label, size, True) + 6
    c.rect(x, cy - 11, w, 22, fill="#0A0A0C8C", radius=11)
    c.rect(x + .5, cy - 10.5, w - 1, 21, radius=10.5, stroke="#FFFFFF1A", width=1)
    c.glyph(x + 15, cy, icon, size=13, color="#D8DAE0")
    c.text(x + 27, cy, label, size=size, color="#F5F5F7", bold=True)
    return x + w


def preview_hero(st, card, W):
    p, H, r = st["pal"], HERO_H, 14
    nodes, _ = art_background(st, card, W, H, r, wide=True)
    c = Canvas(W, H)
    ui.band_fill(c, 0, 0, W, H * .35, True, INK, 90, 0, steps=4, radii=(r, r, 0, 0))
    ui.band_fill(c, 0, H * .35, W, H * .65, True, INK, 0, 238, steps=10, radii=(0, 0, r, r))
    label = "PLAYING NOW" if card["running"] else "LAST PLAYED"
    lw = ui.text_width(label, 10, True) + 20
    under = Canvas(W, H)
    under.circle(W - 26, 25, 15, fill="#0A0A0CB8")
    nodes.append(under.node())
    source_mark(nodes, c, st, card["source"], W - 26, 25, 20, W, H)
    c.rect(12, 12, lw, 22, fill="#0A0A0C99", radius=11)
    c.text(12 + lw / 2, 23, label, size=10, color="#E6E8EE", anchor="center", bold=True)
    c.text(14, H - 58, ui.fit(card["name"], 22, W - 100, True), size=22, color="#FFFFFF", bold=True)
    x, cy = 14, H - 28
    limit = W - 14 - 68
    acct = card["account"]
    chips = [("clock", model.playtime(card["mins"]) if card["mins"] else "Not played yet")]
    if acct:
        chips.append(("user", acct["persona"]))
    if card["last"] and not card["running"]:
        chips.append(("calendar-blank", model.ago(card["last"], st["now"])))
    for icon, text in chips:
        w = 12 + 15 + ui.text_width(text, 11, True) + 6
        if x + w > limit:
            text = ui.fit(text, 11, max(30, limit - x - 12 - 15 - 6), True)
            w = 12 + 15 + ui.text_width(text, 11, True) + 6
            if x + w > limit:
                break
        x = _chip(c, x, cy, icon, text) + 6
    cx, cy = W - 14 - 24, H - 14 - 24
    c.circle(cx, cy, 27, stroke="#FFFFFF24", width=6)
    c.circle(cx, cy, 24, fill="#F5F5F7")
    c.glyph(cx + 1.5, cy, "play", size=20, color="#111216", fill=True)
    c.rect(.5, .5, W - 1, H - 1, radius=r - .5, stroke="#FFFFFF1F", width=1)
    nodes.append(c.node(id=f"ph:{card['appid']}", tooltip="Play " + card["name"]))
    return ui.layers(H, *nodes)


def preview_view(st):
    p, W = st["pal"], st["W"]
    cur = st["current"]
    live = bool(cur and st["steam_running"])
    cards = [x for x in st["lib"].cards(model.AUTO, "", cur, st["running_app"]) if x["last"] or x["running"]]
    epic = st["lib"].epic_user if cards and cards[0]["source"] == otherlib.EPIC else ""
    strip = Canvas(W, 44)
    nodes = []
    strip.rect(0, 0, W, 44, fill=p.surface, radius=12)
    if live or epic:
        avatar(nodes, strip, p, {"persona": epic, "avatar": ""} if epic else cur, 22, 22, 16, W, 44)
        strip.circle(34, 34, 6, fill=p.ring)
        strip.circle(34, 34, 4.5, fill=p.green)
    kind, label = status(st)
    name = epic or (cur["persona"] if live else "Steam")
    strip.text(46, 16, ui.fit(name, 13.5, W - 46 - 44, True), size=13.5, color=p.text, bold=True)
    sub = {"on": "Signed in to Steam", "play": label, "busy": label, "off": "Not running", "wait": "Starting…"}[kind]
    if epic and kind in ("on", "off", "wait"):
        sub = "Signed in to Epic Games"
    strip.text(46, 31, ui.fit(sub, 11, W - 46 - 44), size=11, color=p.green if kind == "play" else p.dim)
    if epic:
        source_mark(nodes, strip, st, otherlib.EPIC, W - 24, 22, 24, W, 44)
    elif live:
        steam_mark(nodes, strip, st, W - 24, 22, 24, W, 44)
    else:
        steam_mark(nodes, strip, st, 22, 22, 26, W, 44)
    parts = [ui.layers(44, *(nodes + [strip.node()]))]
    if cards:
        parts.append(preview_hero(st, cards[0], W))
        rest = cards[1:5]
        if rest:
            parts.append(section_canvas(st, "RECENT", "", W).node())
            w = round((W - 8 * 3) / 4, 1)
            parts.append(fenn.row([mini_poster(st, x, w, round(w * 4 / 3)) for x in rest], gap=8))
        note = Canvas(W, 16)
        note.text(W / 2, 8, "Middle-click the taskbar item to play " + ui.fit(cards[0]["name"], 11, W - 190), size=11, color=p.dim, anchor="center")
    else:
        note = Canvas(W, 16)
        note.text(W / 2, 8, "Click to search or switch account", size=11, color=p.dim, anchor="center")
    parts.append(note.node())
    return fenn.column(parts, gap=12)


# --- taskbar item ------------------------------------------------------------------------------

def bar_view(st):
    """(view, width): three covers fanned out, the game, and what Steam is doing."""
    p = st["pal"]
    kind, label = status(st)
    cur = st["current"]
    cards = [x for x in st["lib"].cards(model.AUTO, "", cur, st["running_app"]) if x["last"] or x["running"]]
    top = cards[0] if cards else None
    wait = st.get("launching")
    outside = bool(top) and top["source"] != otherlib.STEAM       # Steam being closed says nothing about it
    if not cards or (kind == "off" and not outside):
        name = "Steam"
    else:
        name = top["name"]
    if kind == "busy" and wait and not st["job"]:
        name = wait["name"]
    elif st["job"] and st["job"].get("game"):
        name = st["job"]["game"]["name"]
    # the second line belongs to the game shown: Steam's account only under a Steam game
    foreign = outside and kind in ("on", "off", "wait")
    if foreign:
        sub = st["lib"].source_label(top["source"])
    elif kind == "play":
        since = st.get("play_since") or 0
        sub = "Playing" + (" · " + clock(st["now"] - since) if since else "")
    elif kind == "busy":
        sub = "Starting…"
        if st["job"]:
            acct = st["job"]["account"]
            sub = f"Switching to {acct['persona']}…"
    elif kind == "on":
        sub = "Steam · " + cur["persona"]
    elif kind == "off":
        sub = "Not running"
    else:
        sub = "Starting…"
    sub = ui.fit(sub, 10.5, 150)
    fan_w = 40 if cards else 28
    x_text = 8 + fan_w + 10
    W = int(x_text + max(ui.text_width(ui.fit(name, 13, 150, True), 13, True), ui.text_width(sub, 10.5) + 11) + 16)
    W = max(124, min(W, 250))
    c = Canvas(W, BAR_H)
    tint = {"play": (p.green, 0x2C, 0x80), "busy": (p.amber, 0x26, 0x66)}.get(kind)
    if tint:
        c.rect(0, 0, W, BAR_H, fill=ui.alpha(tint[0], tint[1]), radius=11)
        c.rect(.5, .5, W - 1, BAR_H - 1, radius=10.5, stroke=ui.alpha(tint[0], tint[2]), width=1)
    else:
        c.rect(0, 0, W, BAR_H, fill="#EAC4842E" if p.dark else "#B5832E26", radius=11)
        c.rect(.5, .5, W - 1, BAR_H - 1, radius=10.5, stroke="#FFFFFF24" if p.dark else "#00000022", width=1)
    nodes = [c.node()]
    over = Canvas(W, BAR_H)
    if cards:
        recent = cards[:3]
        # back to front so the newest is on top; each is 24 x 32 and the next one hides part of it
        for i in reversed(range(len(recent))):
            card = recent[i]
            x, y = 8 + (16 if i == 2 else 8 if i == 1 else 0), 4
            pic = card["art"].get("portrait") or card["art"].get("header")
            if pic:
                nodes.append(ui.place(fenn.image(path=pic, width=24, height=32, rounding=5), x, y, 24, 32, W, BAR_H))
            else:
                over.rect(x, y, 24, 32, fill=ui.mix(_hue(card["name"]), "#000000", .25), radius=5)
            if i > 0:                                   # the visible 8 points of a cover behind are dimmed
                over.rrect(x + 16, y, 8, 32, (0, 5, 5, 0), "#0A0A0C" + ("88" if i == 2 else "55"))
            else:
                over.rect(x + .5, y + .5, 23, 31, radius=4.5, stroke="#FFFFFF38", width=1)
    else:
        steam_mark(nodes, over, st, 8 + 14, 20, 26, W, BAR_H)
    name_c = p.faint if kind == "off" and not outside else p.text
    over.text(x_text, 14, ui.fit(name, 13, W - x_text - 12, True), size=13, color=name_c, bold=True)
    signed = foreign and top["source"] == otherlib.EPIC and bool(st["lib"].epic_user)
    dot = (p.green if signed else p.faint) if foreign else _dot(p, kind)     # green: signed in
    over.circle(x_text + 3, 28.5, 3, fill=dot)
    over.text(x_text + 11, 28.5, ui.fit(sub, 10.5, W - x_text - 22), size=10.5,
              color=p.green if kind == "play" else p.amber if kind == "busy" else p.dim, bold=kind in ("play", "busy"))
    if kind == "busy" and st["job"]:
        job = st["job"]
        frac = min(1.0, (job["step"] + .5) / max(1, len(job["steps"])))
        over.rect(10, BAR_H - 5, W - 20, 2, fill="#FFFFFF26", radius=1)
        over.rect(10, BAR_H - 5, max(2, (W - 20) * frac), 2, fill=p.amber, radius=1)
    nodes.append(over.node())
    return ui.layers(BAR_H, *nodes), W


def bar_tooltip(st):
    """What Steam is doing; when the item shows another launcher's game, that game instead."""
    kind, label = status(st)
    if kind in ("on", "off", "wait"):
        cards = [x for x in st["lib"].cards(model.AUTO, "", st["current"], st["running_app"]) if x["last"] or x["running"]]
        if cards and cards[0]["source"] != otherlib.STEAM:
            return f"{cards[0]['name']} · {st['lib'].source_label(cards[0]['source'])}"
    return label


def bar_menu(st):
    items = []
    last = st["lib"].last_game()
    if last and str(st["running_app"]) != last:
        items.append(fenn.menu_item("m:last", "Play " + ui.fit(st["lib"].games[last]["name"], 12, 200, True), "play"))
    if st["lib"].root:
        items.append(fenn.menu_item("m:open", "Open Steam", "steam-logo"))
    items.append(fenn.menu_item("m:add", "Add a game…", "plus"))
    cur = st["current"]
    for a in st["lib"].accounts:
        if cur and a["accountid"] == cur["accountid"] and st["steam_running"]:
            continue
        items.append(fenn.menu_item("m:sw:" + a["account"], "Switch to " + a["persona"], "user-switch"))
    items.append(fenn.menu_item("m:refresh", "Refresh", "arrow-clockwise"))
    return items
