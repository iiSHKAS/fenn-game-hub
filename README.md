# Game Hub

**Your Steam and Epic games, and any game you add, on the Windows taskbar. Pick a game and it starts.**

If that account is already signed in, the game starts right away. If not, the plugin restarts Steam on that account and then starts the game. It never asks for, reads or stores your password.

Game Hub works with **Steam** (including account switching), the **Epic Games Launcher**, and **any program you add by path**.

<p align="center">
  <img src="docs/images/taskbar.png" alt="The Game Hub item on the taskbar and its states" width="820">
</p>

*The pictures on this page are rendered from the plugin's design, with real game covers and sample accounts. On your PC you see your own games, avatars and names.*

---

## On the taskbar

The item shows your last played game and who is signed in. It turns **green** while you play, with a timer, and **amber** while it switches accounts.

| Action | What happens |
| :--- | :--- |
| **Hover** | Opens the quick card |
| **Click** | Opens the full panel |
| **Middle-click** | Plays your last game |
| **Right-click** | Menu: play the last game, open Steam, switch account, refresh |

## Hover card

A quick look without opening the panel:

- **Who is signed in** to Steam right now.
- **Your last game**, with hours played, its account and when you last played it.
- **Up to four more recent games.**

Click the big play button or any small cover to start that game.

<p align="center">
  <img src="docs/images/hover.png" alt="The hover card" width="360">
</p>

## Panel

Your installed Steam games from every library folder, most recently played first.

- **Click a cover** to play.
- **Hours played** and the last session are written on the covers.
- **The small picture with an arrow** at the top of a cover shows which account will start the game. Click it to change that.
- **Deleted games are left out**, including ones that left some files behind.

<p align="center">
  <img src="docs/images/panel.png" alt="The panel with installed games as covers" width="456">
</p>

## Search

Type part of a name and press **Enter** to play the first result. Each result shows the hours and the account it will start with. Under the results you can choose the account for the first game, or open its page in Steam.

<p align="center">
  <img src="docs/images/search.png" alt="Search results" width="456">
</p>

## Accounts

You decide which account starts a game, in three ways:

| Choice | Which account starts the game | Where to set it |
| :--- | :--- | :--- |
| **Auto** *(default)* | The one that played it last | Nothing to set up |
| **One account for everything** | The one you pick | Button next to the search box |
| **One account for one game** | The one you pick for that game | Arrow at the top of the cover |

A choice made for one game wins over the other two, and it is saved.

In the list for one game, each row shows that account's own hours. Pick **Auto** to remove your choice, or press a row's **play** button to use that account just once.

<p align="center">
  <img src="docs/images/game-account.png" alt="Choosing the account for one game" width="456">
</p>

## Epic Games

Installed Epic games show up on their own, marked with the launcher's icon, with the launcher's covers. Both the current launcher and the older one are read. Epic starts them with whichever Epic account is signed in, and with the current launcher its display name is shown. Game Hub does not switch Epic accounts.

## Add your own game

Press the **Add game** tile at the end of the grid (or right-click the taskbar item, **Add a game…**) and choose a program or shortcut (`.exe`, `.lnk`, `.url`, `.bat`). Its icon becomes its cover. Click the **three dots** on its cover to rename it, change the file, open its folder or remove it.

## Your own pictures

For **any** game, open its menu (top right of the cover) and press **Choose a picture…**. A cover is cut to fit; a square picture, an `.ico` file or a program's icon is shown whole in the middle. **Use the original picture** undoes it.

## Switching accounts

Steam is signed in to one account at a time, so switching means restarting it. The panel shows each step:

1. Steam closes.
2. Steam opens again and signs in to the chosen account.
3. Your game starts.

**Hide** closes the panel while the switch carries on. **Cancel** stops before the next step.

> **Heads up:** if a game is running, you are asked first, because it will be closed. Save your progress before you confirm.

<p align="center">
  <img src="docs/images/switching.png" alt="The switching screen" width="456">
</p>

## Requirements

- **Windows**
- **[Fenn](https://fenn.click)**
- **Steam** and / or the **Epic Games Launcher** (neither is needed for games you add)
- **Python 3** that runs as `python` (tick *Add Python to PATH* when you install it). No extra packages.

Sign in to each account in Steam **once** with **Remember me** ticked, so Steam can switch without a password. If it still asks for a password or a Steam Guard code, type it in Steam's own window.

## Privacy

**What it reads, on your PC**

- Steam's files and registry entries: installed games, remembered accounts (names and avatars), play times and cover art.
- The Epic Games Launcher's list of installed games, its picture cache, and the display name of the signed-in account (from the launcher's `auth.json`; the email in it is not used, and the token file is never opened).
- The list of running programs, to know whether a game is open.

**What it changes, when you start or switch**

- Starts games, and closes and starts Steam to switch accounts.
- Closes a running game after you confirm. A game or Steam that does not close on its own is force-closed.
- Sets two Steam registry values, `AutoLoginUser` and `RememberPassword`, to sign in to the chosen account.

**What it sends over the internet**

- Only requests to Steam's image server (`cdn.cloudflare.steamstatic.com`) or Epic's (the address in the launcher's own cache) when a game has no cover on your PC.
- No analytics. Your account details are not sent anywhere.

**What it saves**, in its own data folder

- Your account choices, added games, chosen pictures, play times of non-Steam games, downloaded covers, and a small log of games started and accounts switched. The log includes account login names.

## Good to know

- For Epic and added games, play time is counted by Game Hub itself, only while Fenn is running.
- The file window and the picture resizing run through `winhelper.ps1` (Windows PowerShell).
- Hours come from the Steam files on this PC, so they can differ from your online profile.
- In Auto, the hours on a cover are the total of all your accounts on this PC.

---

[MIT License](LICENSE) · Made by **SHKAS** ([@iishkas](https://github.com/iishkas))

*Not affiliated with or endorsed by Valve. Steam and the Steam logo are trademarks of Valve Corporation. Epic Games and its logo are trademarks of Epic Games, Inc. Game names and cover art belong to their owners.*
