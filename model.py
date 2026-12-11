"""What the panel shows, worked out from Steam's files: the games in the order they are offered,
which account each one is played with, and the words for times. No drawing, no Fenn."""

import os
import time

import otherlib
import steamlib

AUTO = "auto"


class Library:
    """A snapshot of the installed games and Steam's accounts. scan() reads them again."""

    def __init__(self, root, art_dir=None, custom=None, covers=None, plays=None, epic=None):
        self.root = root
        self.art_dir = art_dir
        self.libs, self.accounts, self.games, self.stats, self.art = [], [], {}, {}, {}
        self.scanned = 0.0
        self.signature = ()
        self.pins = {}                      # appid -> account login the player chose for that game
        self.logo = steamlib.logo_path(root)
        self.custom = custom if custom is not None else []    # games added by path (saved entries)
        self.covers = covers if covers is not None else {}    # appid -> pictures the player chose
        self.plays = plays                                    # otherlib.Plays: non-Steam play time
        self.epic = epic                                      # where to look for Epic (None: not at all)
        self.epic_signature = ()
        self.epic_user = ""                                   # display name signed in to Epic
        self.epic_logo = ""                                   # the launcher's icon, once it was saved

    def scan(self):
        root = self.root
        libs, accounts, games = [], [], {}
        if root:
            libs = steamlib.libraries(root)
            self.signature = steamlib.library_signature(libs)      # before reading: a change meanwhile shows
            accounts = steamlib.accounts(root)
            found = steamlib.installed_games(libs)
            games = steamlib.real_games(found, steamlib.app_info(root, found))
        art = {appid: steamlib.artwork(root, appid, self.art_dir) for appid in games}
        for game in games.values():
            game["source"] = otherlib.STEAM
        if self.epic:
            self.epic_signature = otherlib.epic_signature(self.epic)
            self.epic_user = otherlib.epic_user(self.epic)
            for appid, game in otherlib.epic_games(self.epic).items():
                games[appid] = game
                art[appid] = otherlib.epic_cover_files(appid, self.art_dir) if self.art_dir else {}
        self.libs, self.accounts, self.games, self.art = libs, accounts, games, art
        logo = os.path.join(self.art_dir, "epic_logo.png") if self.art_dir else ""
        self.epic_logo = logo if os.path.isfile(logo) else ""
        self.stats = {a["accountid"]: steamlib.play_stats(root, a["accountid"]) for a in accounts}
        self.apply_custom()
        self.scanned = time.time()

    def apply_custom(self):
        """Puts the games added by path and the chosen pictures over what was scanned. Safe to call
        again after either changes."""
        wanted = otherlib.custom_games(self.custom)
        for appid in [a for a, g in self.games.items() if g.get("source") == otherlib.CUSTOM and a not in wanted]:
            del self.games[appid]
            self.art.pop(appid, None)
        self.games.update(wanted)
        for entry in self.custom:
            self.art[entry["id"]] = dict(entry.get("art") or {})
        for appid in self.games:
            chosen = {k: v for k, v in (self.covers.get(appid) or {}).items() if os.path.isfile(v)}
            if chosen:
                self.art[appid] = chosen

    def restore_art(self, appid):
        """Back to the game's own picture."""
        game = self.games.get(appid)
        if not game:
            return
        if game["source"] == otherlib.STEAM:
            self.art[appid] = steamlib.artwork(self.root, appid, self.art_dir)
        elif game["source"] == otherlib.EPIC:
            self.art[appid] = otherlib.epic_cover_files(appid, self.art_dir) if self.art_dir else {}
        self.apply_custom()

    def source_label(self, source):
        """"Epic · name" when the Epic account is known, else the plain name of where a game is from."""
        if source == otherlib.EPIC and self.epic_user:
            return "Epic · " + self.epic_user
        return otherlib.SOURCE_NAMES[source]

    def is_steam(self, appid):
        game = self.games.get(appid)
        return bool(game) and game.get("source", otherlib.STEAM) == otherlib.STEAM

    def stale(self):
        """True when games were added or removed since the last scan."""
        if self.epic and otherlib.epic_signature(self.epic) != self.epic_signature:
            return True
        return bool(self.libs) and steamlib.library_signature(self.libs) != self.signature

    # accounts

    def account(self, login):
        for a in self.accounts:
            if a["account"].lower() == str(login).lower():
                return a
        return None

    def account_by_id(self, accountid):
        for a in self.accounts:
            if a["accountid"] == accountid:
                return a
        return None

    def account_by_steamid(self, steamid):
        for a in self.accounts:
            if a["steamid"] == str(steamid):
                return a
        return None

    # per game

    def played(self, appid, accountid):
        """(last played, minutes) of a game on one account; (0, 0) for never."""
        return self.stats.get(accountid, {}).get(appid, (0, 0))

    def best_account(self, appid):
        """The account a game was last played with; else the one that owns the install; else None."""
        best, best_key = None, (0, 0)
        for a in self.accounts:
            last, mins = self.played(appid, a["accountid"])
            if (last, mins) > best_key:
                best, best_key = a, (last, mins)
        if best:
            return best
        game = self.games.get(appid)
        return self.account_by_steamid(game["owner"]) if game else None

    def pinned(self, appid):
        """The account the player chose for this game, or None."""
        login = self.pins.get(appid)
        return self.account(login) if login else None

    def last_game(self):
        """appid of the game played most recently on any account, or None."""
        best, best_t = None, 0
        for appid in self.games:
            last = self.totals(appid)[0]
            if last > best_t:
                best, best_t = appid, last
        return best

    def totals(self, appid):
        """(last played, minutes) over every account."""
        if appid in self.games and not self.is_steam(appid):
            return self.plays.get(appid) if self.plays else (0, 0)
        every = [self.played(appid, a["accountid"]) for a in self.accounts]
        return max((t for t, _ in every), default=0), sum(m for _, m in every)

    def account_for(self, appid, mode, current):
        """The account that starts the game: the one chosen for this game, else the chosen one, or in
        Auto the game's own. Falls back to whoever is signed in, then to the first account.
        None for games that are not Steam's."""
        if appid in self.games and not self.is_steam(appid):
            return None
        pin = self.pinned(appid)
        if pin:
            return pin
        if mode != AUTO:
            return self.account(mode) or current or (self.accounts[0] if self.accounts else None)
        return self.best_account(appid) or current or (self.accounts[0] if self.accounts else None)

    def has_art(self, appid):
        return bool(self.art.get(appid))

    def cards(self, mode, query, current, running):
        """Games in the order they are shown. Each: appid, name, art, last, mins, account (who starts
        it), dim (the chosen account never played it), ready, running."""
        q = query.strip().lower()
        chosen = self.account(mode) if mode != AUTO else None
        out = []
        for appid, game in self.games.items():
            if q and q not in game["name"].lower():
                continue
            who = self.account_for(appid, mode, current)
            steam = self.is_steam(appid)
            if chosen and steam:
                last, mins = self.played(appid, chosen["accountid"])
            else:
                last, mins = self.totals(appid)
            out.append({"appid": appid, "name": game["name"], "art": self.art.get(appid, {}), "last": last,
                        "mins": mins, "account": who, "ready": game["ready"], "pinned": bool(self.pinned(appid)),
                        "source": game.get("source", otherlib.STEAM), "missing": game.get("missing", False),
                        "dim": steam and bool(chosen) and last == 0 and mins == 0 and game["owner"] != chosen["steamid"],
                        "running": str(running) == appid})
        out.sort(key=lambda c: (not c["running"], c["dim"], -c["last"], c["name"].lower()))
        return out


# --- words ----------------------------------------------------------------------------------

def playtime(minutes):
    if minutes <= 0:
        return "Never played"
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes / 60
    return f"{hours:.0f} h" if hours >= 100 else f"{hours:.1f} h"


def ago(stamp, now=None):
    if not stamp:
        return ""
    seconds = (now or time.time()) - stamp
    if seconds < 3600:
        return "Just now" if seconds < 120 else f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    days = int(seconds // 86400)
    if days == 1:
        return "Yesterday"
    if days < 30:
        return f"{days} d ago"
    if days < 365:
        return f"{days // 30} mo ago"
    return f"{days // 365} y ago"


def meta(card, now=None):
    """The small line under a game: 58.9 h · 2 d ago."""
    if not card["last"] and not card["mins"]:
        return "Not played yet"
    parts = []
    if card["mins"]:
        parts.append(playtime(card["mins"]))
    if card["last"]:
        parts.append(ago(card["last"], now))
    return " · ".join(parts)
