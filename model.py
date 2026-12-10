"""What the panel shows, worked out from Steam's files: the games in the order they are offered,
which account each one is played with, and the words for times. No drawing, no Fenn."""

import time

import steamlib

AUTO = "auto"


class Library:
    """A snapshot of Steam's data. scan() reads it again."""

    def __init__(self, root, art_dir=None):
        self.root = root
        self.art_dir = art_dir
        self.libs, self.accounts, self.games, self.stats, self.art = [], [], {}, {}, {}
        self.scanned = 0.0
        self.signature = ()
        self.pins = {}                      # appid -> account login the player chose for that game
        self.logo = steamlib.logo_path(root)

    def scan(self):
        root = self.root
        self.libs = steamlib.libraries(root)
        self.signature = steamlib.library_signature(self.libs)      # before reading: a change meanwhile shows
        self.accounts = steamlib.accounts(root)
        found = steamlib.installed_games(self.libs)
        self.games = steamlib.real_games(found, steamlib.app_info(root, found))
        self.stats = {a["accountid"]: steamlib.play_stats(root, a["accountid"]) for a in self.accounts}
        self.art = {appid: steamlib.artwork(root, appid, self.art_dir) for appid in self.games}
        self.scanned = time.time()

    def stale(self):
        """True when games were added or removed since the last scan."""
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
            last = max((self.played(appid, a["accountid"])[0] for a in self.accounts), default=0)
            if last > best_t:
                best, best_t = appid, last
        return best

    def account_for(self, appid, mode, current):
        """The account that starts the game: the one chosen for this game, else the chosen one, or in
        Auto the game's own. Falls back to whoever is signed in, then to the first account."""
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
            if chosen:
                last, mins = self.played(appid, chosen["accountid"])
            else:
                every = [self.played(appid, a["accountid"]) for a in self.accounts]
                last, mins = max((t for t, _ in every), default=0), sum(m for _, m in every)
            out.append({"appid": appid, "name": game["name"], "art": self.art.get(appid, {}), "last": last,
                        "mins": mins, "account": who, "ready": game["ready"], "pinned": bool(self.pinned(appid)),
                        "dim": bool(chosen) and last == 0 and mins == 0 and game["owner"] != chosen["steamid"],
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
