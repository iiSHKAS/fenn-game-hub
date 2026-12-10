"""Game Hub, Steam on Fenn's taskbar: see who is signed in, switch account and start a game in one tap.

Pick a game: if the account that should play it is already signed in, it just starts. If not,
Steam is closed, reopened as that account, and the game is started once it is signed in.
"Auto" plays every game with the account it was last played with; or pick an account to play as.
"""

import ctypes
import os
import threading
import time

import fenn
import model
import steamlib
import ui
import views

app = fenn.Plugin()
ROOT = steamlib.steam_root()
ACTIONS_LOG = os.path.join(app.data_dir, "actions.log")
DRY = os.environ.get("STEAM_DRY_RUN") == "1" or os.path.exists(os.path.join(app.data_dir, "dry-run"))
FLASH_SECONDS = 6
RESCAN_AFTER = 25            # seconds: a panel opened later than this rereads Steam's files
FRAME = 0.029                # seconds between animation frames of the switching screen


def note(message):
    try:
        with open(ACTIONS_LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {message}\n")
        if os.path.getsize(ACTIONS_LOG) > 60000:
            with open(ACTIONS_LOG, encoding="utf-8") as f:
                tail = f.read()[-20000:]
            with open(ACTIONS_LOG, "w", encoding="utf-8") as f:
                f.write(tail)
    except OSError:
        pass


runner = steamlib.Runner(ROOT, dry=DRY, log=note) if ROOT else None
lib = model.Library(ROOT, art_dir=os.path.join(app.data_dir, "art"))
if ROOT:
    lib.scan()

saved = app.load("settings", {}) or {}
pins = {str(k): str(v) for k, v in (saved.get("pins") or {}).items()}      # appid -> account login
lib.pins = pins
ui_state = {"mode": saved.get("mode", model.AUTO), "query": "", "job": None, "confirm": None, "flash": None,
            "popup_w": 428, "preview_w": 332, "scanning": False, "last_running": 0,
            "picker": False, "pick_for": None, "play_since": 0, "launching": None}


# --- the moment ---------------------------------------------------------------------------------

def snapshot():
    """Everything the views need, read fresh."""
    user, running = steamlib.signed_in() if ROOT else (0, False)
    mode = ui_state["mode"]
    if mode != model.AUTO and not lib.account(mode):
        mode = ui_state["mode"] = model.AUTO
    return {"pal": views.Pal(app.dark), "lib": lib, "W": ui_state["popup_w"], "mode": mode,
            "query": ui_state["query"], "job": ui_state["job"], "confirm": ui_state["confirm"],
            "flash": ui_state["flash"], "now": time.time(), "steam_running": running,
            "current": lib.account_by_id(user) if user else None,
            "running_app": steamlib.running_app() if running else 0,
            "picker": ui_state["picker"], "pick_for": ui_state["pick_for"],
            "show_avatars": mode == model.AUTO, "play_since": ui_state["play_since"],
            "launching": ui_state["launching"]}


def refresh(force=False, typing=False):
    """Build every view and send what changed. typing=True (a keystroke or a tap inside the open
    panel) sends only the panel: the taskbar item and the hover card cannot have changed."""
    if force:
        app._sent.clear()
    if not app.taskbar:
        return
    st = snapshot()
    if typing and app.popup_open:
        return app.popup(views.popup_view(st))
    track_games(st)
    bar, width = views.bar_view(st)
    kind, label = views.status(st)
    app._once("bar", fenn._clean({"type": "bar", "view": bar, "width": width, "tooltip": label,
                                  "menu": views.bar_menu(st)}))
    if app.popup_open:        # a card over the open panel would overlap it
        app.clear_preview()
    else:
        app.preview(views.preview_view(dict(st, W=ui_state["preview_w"])))
    app.popup(views.popup_view(st))


def track_games(st):
    """When a game ends Steam writes its play time: read the files again soon after."""
    now_app = st["running_app"]
    wait = ui_state["launching"]
    if wait and (str(now_app) == wait["appid"] or wait["until"] < time.time()):
        ui_state["launching"] = None
    if ui_state["last_running"] and not now_app:
        rescan(delay=2.0)
    if now_app and now_app != ui_state["last_running"]:
        ui_state["play_since"] = time.time()
    elif not now_app:
        ui_state["play_since"] = 0
    st["play_since"] = ui_state["play_since"]
    ui_state["last_running"] = now_app


def next_tick():
    if ui_state["job"] or ui_state["launching"]:
        return 0.7
    if app.popup_open or app.preview_open:
        return 1.5
    return 1.0 if ui_state["last_running"] else 4.0


def tick():
    flash = ui_state["flash"]
    if flash and flash[2] <= time.time():
        ui_state["flash"] = None
    if lib.stale():                      # a game was installed or removed: read the list again
        rescan()
    refresh()
    app.retime(tick, next_tick())


# --- animation: only while the switching screen is on show ------------------------------------------

animating = False


def fine_timer(on):
    """Windows wakes timers every 15.6 ms by default, which makes frames uneven: ask for 1 ms."""
    try:
        winmm = ctypes.windll.winmm
        (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)
    except (AttributeError, OSError):
        pass


def animate():
    global animating
    on = bool(ui_state["job"] and app.popup_open and app.taskbar)
    if on != animating:
        animating = on
        fine_timer(on)
    if not on:
        app.retime(animate, 3600)
        return
    app.popup(views.popup_view(snapshot()))


def start_animation():
    app.retime(animate, FRAME, now=True)


def set_flash(kind, text):
    ui_state["flash"] = (kind, text, time.time() + FLASH_SECONDS)


def save():
    app.save("settings", {"mode": ui_state["mode"], "pins": pins})


# --- reading Steam again ----------------------------------------------------------------------------

def rescan(delay=0.0):
    if not ROOT or ui_state["scanning"]:
        return
    ui_state["scanning"] = True

    def work():
        try:
            time.sleep(delay)
            fresh = model.Library(ROOT, art_dir=lib.art_dir)
            fresh.pins = pins
            fresh.scan()
            app.post({"type": "scanned", "lib": fresh})
            missing = [a for a in fresh.games if not fresh.art.get(a, {}).get("portrait")]
            for appid in missing[:12]:                 # pictures Steam never downloaded: fetch the cover
                if steamlib.download_art(appid, fresh.art_dir):
                    fresh.art[appid] = steamlib.artwork(ROOT, appid, fresh.art_dir)
            if missing:
                app.post({"type": "scanned", "lib": fresh})
        finally:
            ui_state["scanning"] = False

    threading.Thread(target=work, daemon=True).start()


@app.on_message("scanned")
def on_scanned(msg):
    global lib
    lib = msg["lib"]
    lib.pins = pins
    refresh()


# --- starting games and switching ---------------------------------------------------------------------

def current_account():
    user, running = steamlib.signed_in()
    return (lib.account_by_id(user) if user else None), running


def request_launch(appid, acct=None):
    """A game was picked: play it now, or ask before closing what is running, or switch first.
    `acct` plays it once as that account instead of the chosen one."""
    game = lib.games.get(appid)
    if not game or ui_state["job"] or not runner:
        return
    cur, running = current_account()
    acct = acct or lib.account_for(appid, ui_state["mode"], cur)
    if acct is None:
        set_flash("error", "No Steam account found. Sign in to Steam once first.")
        return refresh()
    ui_state["confirm"] = None
    now_app = steamlib.running_app() if running else 0
    if now_app and str(now_app) == appid and cur and cur["accountid"] == acct["accountid"]:
        set_flash("info", f"{game['name']} is already running")
        return refresh()
    same = bool(running and cur and cur["accountid"] == acct["accountid"])
    pids = steamlib.game_processes(lib.libs)
    busy_game = lib.games.get(str(now_app)) if now_app else None
    if (now_app or pids) and (not same or str(now_app) != appid):
        name = busy_game["name"] if busy_game else "A game"
        verb = f"Switching to {acct['persona']}" if not same else f"Starting {game['name']}"
        ui_state["confirm"] = {"title": f"{name} is running", "sub": f"{verb} will close it.",
                               "appid": appid, "account": acct["account"], "same": same}
        return refresh()
    if same:
        launch_now(game, acct)
    else:
        start_job(acct, game)


def launch_now(game, acct):
    note(f"launch {game['name']} ({game['appid']}) as {acct['account']}")
    runner.launch(game["appid"])
    mark_launching(game)
    set_flash("ok", f"Starting {game['name']}")
    close_after_launch()
    refresh()
    app.retime(tick, next_tick())


def mark_launching(game):
    """The taskbar item says "Starting…" at once instead of waiting for Steam to report the game."""
    ui_state["launching"] = {"appid": game["appid"], "name": game["name"], "until": time.time() + 45}


def close_after_launch():
    if app.popup_open:
        app.close_popup()


def start_job(acct, game=None, close_games=False):
    """Switch to acct (when it is not the signed-in one) and start game."""
    cur, running = current_account()
    steps = []
    pids = steamlib.game_processes(lib.libs) if close_games else []
    if pids or (close_games and running):
        steps.append("Closing the game")
    if running:
        steps.append("Closing Steam")
    steps.append(f"Signing in as {acct['persona']}")
    if game:
        steps.append(f"Starting {game['name']}")
    title = (f"Switching to {acct['persona']}" if not game else f"{game['name']} · {acct['persona']}")
    ui_state["job"] = {"title": title, "steps": steps, "step": 0, "account": acct, "game": game,
                       "from": cur if running else None, "cancel": False, "since": time.time()}
    ui_state["picker"] = False
    ui_state["pick_for"] = None
    ui_state["confirm"] = None
    ui_state["flash"] = None
    note(f"job: {title}; steps={steps}; dry={DRY}")

    def advance(n):
        app.post({"type": "job_step", "step": n})

    def work():
        n = 0
        try:
            if "Closing the game" in steps:
                runner.close_games(pids)
                n += 1
                advance(n)
            if running:
                if not runner.shutdown_steam():
                    raise RuntimeError("Steam would not close")
                n += 1
                advance(n)
            if ui_state["job"] and ui_state["job"].get("cancel"):
                raise RuntimeError("Cancelled")
            runner.sign_in_as(acct["account"])
            if DRY:
                time.sleep(1.5)
            elif not steamlib.wait_for_account(acct["accountid"]):
                raise RuntimeError(f"Couldn't sign in as {acct['persona']}. Open Steam and sign in once.")
            n += 1
            advance(n)
            if game:
                if ui_state["job"] and ui_state["job"].get("cancel"):
                    raise RuntimeError("Cancelled")
                if not DRY:
                    time.sleep(2.5)           # Steam needs a moment after signing in before it takes commands
                runner.launch(game["appid"])
                time.sleep(0.8)
            app.post({"type": "job_done", "ok": True, "game": game["name"] if game else "", "appid": game["appid"] if game else "",
                      "persona": acct["persona"]})
        except Exception as e:
            note(f"job failed: {e}")
            app.post({"type": "job_done", "ok": False, "error": str(e), "cancelled": str(e) == "Cancelled"})

    threading.Thread(target=work, daemon=True).start()
    refresh()
    app.retime(tick, next_tick())
    start_animation()


@app.on_message("job_step")
def on_job_step(msg):
    job = ui_state["job"]
    if job:
        step = min(msg["step"], len(job["steps"]) - 1)
        if step != job["step"]:
            now = time.time()
            job["from_frac"] = views.job_progress(job, now)
            job["step"], job["since"] = step, now
        refresh()


@app.on_message("job_done")
def on_job_done(msg):
    ui_state["job"] = None
    if msg.get("ok"):
        if msg.get("game") and msg.get("appid"):
            mark_launching({"appid": msg["appid"], "name": msg["game"]})
        set_flash("ok", f"Started {msg['game']} as {msg['persona']}" if msg.get("game") else f"Signed in as {msg['persona']}")
        if msg.get("game"):
            close_after_launch()
    elif msg.get("cancelled"):
        set_flash("info", "Cancelled")
    else:
        set_flash("error", msg.get("error") or "That didn't work")
    rescan(delay=3.0)
    refresh()
    app.retime(tick, next_tick())


# --- Fenn's own messages ----------------------------------------------------------------------------------

@app.on_message("hello")
@app.on_message("taskbar")
@app.on_message("theme")
def on_shell(_):
    refresh(force=True)


@app.on_message("popup_open")
def on_popup_open(_):
    if time.time() - lib.scanned > RESCAN_AFTER:
        rescan()
    refresh()
    app.retime(tick, next_tick(), now=False)
    if ui_state["job"]:
        start_animation()


@app.on_message("popup_close")
def on_popup_close(_):
    ui_state["picker"] = False
    ui_state["pick_for"] = None
    refresh()
    app.retime(tick, next_tick())


@app.on_message("preview_open")
def on_preview_open(_):
    if time.time() - lib.scanned > RESCAN_AFTER:
        rescan()
    refresh()


@app.on_message("bar_click")
def on_bar_click(msg):
    if msg.get("button") == "middle":
        play_last()


def play_last():
    """Middle click on the taskbar item: start the game played most recently, with its own account."""
    appid = lib.last_game()
    if not appid:
        set_flash("info", "No game played yet")
        return refresh()
    if app.popup_open:
        app.close_popup()
    request_launch(appid)


@app.on_message("layout")
def on_layout(msg):
    target, width = msg.get("target"), msg.get("width")
    if target in ("popup", "preview") and width and int(width) != ui_state[target + "_w"]:
        ui_state[target + "_w"] = int(width)
        refresh()


# --- clicks ----------------------------------------------------------------------------------------------

def click_point(msg):
    v = msg.get("value") or {}
    return float(v.get("x", -1)), float(v.get("y", -1))


@app.on_message("event")
def on_event(msg):
    id_ = msg.get("id") or ""
    if id_ == "q":
        ui_state["query"] = str(msg.get("value") or "")
        if msg.get("kind") == "submit":                       # Enter plays the first game shown
            cur, _ = current_account()
            cards = lib.cards(ui_state["mode"], ui_state["query"], cur, 0)
            if cards:
                return request_launch(cards[0]["appid"])
        ui_state["picker"] = False
        ui_state["pick_for"] = None
        return refresh(typing=True)
    if id_ == "acct":
        ui_state["picker"] = not ui_state["picker"]
        ui_state["pick_for"] = None
        return refresh(typing=True)
    if id_.startswith("g:"):
        appid = id_[2:]
        x, y = click_point(msg)
        if ui_state["query"].strip():
            pick = views.row_action(ui_state["popup_w"], x) == "pick"
        else:
            pw, _ = views.poster_size(ui_state["popup_w"])
            card = next((c for c in lib.cards(ui_state["mode"], "", None, 0) if c["appid"] == appid), None)
            wide = bool(card and card["account"] and (ui_state["mode"] == model.AUTO or card["pinned"]))
            pick = views.poster_action(pw, x, y, wide) == "pick"
        if pick or msg.get("button") in ("right", "secondary"):
            return open_game_menu(appid)
        return request_launch(appid)
    if id_.startswith("a:"):
        index = int(id_[2:])
        acct = lib.accounts[index] if 0 <= index < len(lib.accounts) else None
        ui_state["picker"] = False
        ui_state["pick_for"] = None
        ui_state["mode"] = acct["account"] if acct else model.AUTO
        save()
        return refresh(typing=True)
    if id_.startswith("gm:"):
        appid = ui_state["pick_for"]
        index = int(id_[3:])
        acct = lib.accounts[index] if 0 <= index < len(lib.accounts) else None
        game = lib.games.get(appid or "")
        if not game:
            return refresh(typing=True)
        if views.menu_action(ui_state["popup_w"], click_point(msg)[0]) == "play":
            ui_state["picker"] = False
            ui_state["pick_for"] = None
            refresh(typing=True)
            return request_launch(appid, acct or lib.account_for(appid, model.AUTO, current_account()[0]))
        if acct:
            pins[appid] = acct["account"]
            set_flash("ok", f"{game['name']} will start with {acct['persona']}")
        else:
            pins.pop(appid, None)
            set_flash("info", f"{game['name']} starts with whoever played it last")
        save()
        ui_state["picker"] = False
        ui_state["pick_for"] = None
        return refresh(typing=True)
    if id_ == "gmx":
        ui_state["picker"] = False
        ui_state["pick_for"] = None
        return refresh(typing=True)
    if id_.startswith("pg:") or id_.startswith("ph:"):         # a cover in the hover card
        return play_from_card(id_[3:])
    if id_ == "act":
        cur, _ = current_account()
        cards = lib.cards(ui_state["mode"], ui_state["query"], cur, 0)
        action = views.result_actions(snapshot(), cards[0], ui_state["popup_w"]).hit(*click_point(msg)) if cards else None
        if action == "other":
            return open_game_menu(cards[0]["appid"])
        elif action == "steam" and runner:
            runner.show_game(cards[0]["appid"])
        return refresh()
    if id_ == "job":
        action = views.job_buttons(snapshot(), ui_state["popup_w"]).hit(*click_point(msg))
        if action == "cancel" and ui_state["job"]:
            ui_state["job"]["cancel"] = True
            set_flash("info", "Cancelling…")
        elif action == "hide":
            close_after_launch()
        return refresh()
    if id_ == "banner":
        action = (views.banner_canvas(snapshot()) or ui.Canvas(1, 1)).hit(*click_point(msg))
        return banner_action(action)
    if id_ == "m:last":
        return play_last()
    if id_ == "m:open" and runner:
        return runner.open_steam()
    if id_ == "m:refresh":
        return rescan()
    if id_.startswith("m:sw:"):
        acct = lib.account(id_[5:])
        if acct:
            switch_to(acct)


def open_game_menu(appid):
    if appid in lib.games and lib.accounts:
        ui_state["picker"], ui_state["pick_for"] = True, appid
    refresh(typing=True)


def play_from_card(appid):
    """A click on a cover in the hover card."""
    if app.popup_open:
        app.close_popup()
    request_launch(appid)


def banner_action(action):
    if action == "dismiss":
        ui_state["flash"] = None
    elif action == "confirm_no":
        ui_state["confirm"] = None
    elif action == "confirm_yes":
        c = ui_state["confirm"]
        ui_state["confirm"] = None
        if c:
            acct, game = lib.account(c["account"]), lib.games.get(c["appid"])
            if acct and game and c.get("same"):
                runner.close_games(steamlib.game_processes(lib.libs))
                launch_now(game, acct)
            elif acct:
                start_job(acct, game, close_games=True)
            return
    elif action == "switch_now":
        acct = lib.account(ui_state["mode"])
        if acct:
            switch_to(acct)
    refresh()


def switch_to(acct):
    """Only switch account (no game): confirm first when a game is running."""
    if ui_state["job"] or not runner:
        return
    cur, running = current_account()
    if running and cur and cur["accountid"] == acct["accountid"]:
        set_flash("info", f"Already signed in as {acct['persona']}")
        return refresh()
    now_app = steamlib.running_app() if running else 0
    if now_app or steamlib.game_processes(lib.libs):
        game = lib.games.get(str(now_app)) if now_app else None
        ui_state["confirm"] = {"title": f"{game['name'] if game else 'A game'} is running",
                               "sub": f"Switching to {acct['persona']} will close it.",
                               "appid": "", "account": acct["account"], "same": False}
        return refresh()
    start_job(acct)


# --- start ---------------------------------------------------------------------------------------------------

note(f"started; root={ROOT!r}; games={len(lib.games)}; accounts={len(lib.accounts)}; dry={DRY}")
if ROOT:
    rescan_art = [a for a in lib.games if not lib.art.get(a, {}).get("portrait")]
    if rescan_art:
        rescan()
app.every(next_tick(), tick)
app.every(3600, animate)
refresh()
app.run()
