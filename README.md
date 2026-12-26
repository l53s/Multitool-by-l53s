<div align="center">

```
██╗     ███████╗██████╗ ███████╗
██║     ██╔════╝╚════██╗██╔════╝
██║     ███████╗ █████╔╝███████╗
██║     ╚════██║ ╚═══██╗╚════██║
███████╗███████║██████╔╝███████║
╚══════╝╚══════╝╚═════╝ ╚══════╝
███╗   ███╗██╗   ██╗██╗     ████████╗██╗████████╗ ██████╗  ██████╗ ██╗     
████╗ ████║██║   ██║██║     ╚══██╔══╝██║╚══██╔══╝██╔═══██╗██╔═══██╗██║     
██╔████╔██║██║   ██║██║        ██║   ██║   ██║   ██║   ██║██║   ██║██║     
██║╚██╔╝██║██║   ██║██║        ██║   ██║   ██║   ██║   ██║██║   ██║██║     
██║ ╚═╝ ██║╚██████╔╝███████╗   ██║   ██║   ██║   ╚██████╔╝╚██████╔╝███████╗
╚═╝     ╚═╝ ╚═════╝ ╚══════╝   ╚═╝   ╚═╝   ╚═╝    ╚═════╝  ╚═════╝ ╚══════╝
```

**24 tools. 1 window. Zero bloat.** — *An easy-to-use toolbox for Windows.*

## [⬇ Download for Windows](https://github.com/l53s/windows-multitool/releases/latest)

[![Latest release](https://img.shields.io/github/v/release/l53s/windows-multitool?style=for-the-badge&color=b26bff&label=release)](https://github.com/l53s/windows-multitool/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/l53s/windows-multitool/total?style=for-the-badge&color=b26bff)](https://github.com/l53s/windows-multitool/releases)
[![License](https://img.shields.io/github/license/l53s/windows-multitool?style=for-the-badge&color=b26bff)](LICENSE)
![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-b26bff?style=for-the-badge&logo=windows&logoColor=white)
![No telemetry](https://img.shields.io/badge/telemetry-none-b26bff?style=for-the-badge)
[![CI](https://img.shields.io/github/actions/workflow/status/l53s/windows-multitool/ci.yml?branch=main&style=for-the-badge&color=b26bff&label=tests)](https://github.com/l53s/windows-multitool/actions/workflows/ci.yml)

[Features](#-features) · [Get started](#-get-started) · [Safety](#-safe-by-design) · [Changelog](CHANGELOG.md)

</div>

---

<div align="center">

<!-- demo.gif: see docs/RECORDING.md -->

![l53s Multitool](screenshots/main.png)

</div>

## ▌ What is this?

```
l53s@multitool:~$ ./multitool --help
[*] one window for the small things you do on your PC every day
[*] find duplicates, sort downloads, check hashes, test your network
[*] a task manager, a real terminal, an IP lookup, a proxy checker and a phishing-link scanner
[*] check drivers, Wi-Fi and open ports, start suspicious files in a sandbox
[*] download music & video, convert files, save folders you use often
[*] back up your notes and settings and carry them to the next version
[*] pin favorites, search modules, update yourself — right from the app
[+] runs fully local · no account · no telemetry · no ads
```

## ▌ Features

The sidebar groups the 24 modules into **System · Files · Media · Network · Security** — each group collapses with a click. **Pin any module to a Favorites bar** at the top, and **search modules** by name to jump straight to one.

**System**

| | Module | What it does |
|:---:|---|---|
| `01` | **System info** | Live **CPU + RAM usage**, **GPU + driver status**, **temperatures**, drives and uptime, with bars that turn yellow and red when it gets full |
| `02` | **Task manager** | Every running program in one line with its CPU, memory and graphics card, marked when it uses the **camera**, the **microphone** or the **internet**. Open a line for details, close a program or end it at once; parts of Windows can't be ended |
| `03` | **Cleanup** | Removes empty folders and temp files — you choose how old they must be (1 hour to 30 days, or all) — and names the programs that still use the rest |
| `04` | **Backup** | Saves your notes and settings to a `.zip` and restores them later — so everything carries over to the next version |
| `05` | **Terminal** | A **real terminal inside the app** — pick **PowerShell** or **CMD**, open several **tabs** like in a browser, and everything runs as in their own windows: it is a real Windows console (ConPTY, as in Windows Terminal), so live displays, colors, questions, `Tab` and the arrow keys work. Type **directly** in it, right-click to paste, save multi-command **shortcuts** you can edit, and optionally run **as Administrator** |
| `06` | **RAM cleaner** | Shows how much memory is used and how much is standby, and empties the standby list when a game stutters (needs administrator rights) |

**Files**

| | Module | What it does |
|:---:|---|---|
| `07` | **Notes** | Save folders and files with a name and a note, open them in Explorer with one click |
| `08` | **Sort folder** | Sorts your messy Downloads into Images, Videos, Documents … with a preview first |
| `09` | **Duplicates** | Finds identical files by content and moves the copies you pick to the Recycle Bin |
| `10` | **Largest files** | Shows what eats your disk space, top 10 to 100 |
| `11` | **Folder sizes** | The same for folders: see what takes the space and click your way down, level by level |
| `12` | **Checksum** | MD5 / SHA1 / SHA256, paste an expected hash and see instantly if it matches |

**Media**

| | Module | What it does |
|:---:|---|---|
| `13` | **Download** | Paste a YouTube (and more) link → **MP3** (128–320 kbps) or **MP4** (up to **4K**), with optional browser login for age-restricted videos |
| `14` | **Convert** | Turns local video/audio files into MP3 at the bitrate you choose |

**Network**

| | Module | What it does |
|:---:|---|---|
| `15` | **Network** | Local and public IP, ping, port check and a download speed test |
| `16` | **Connections** | Which programs talk to other devices right now, and which ports on your PC are open — for this PC only or for the whole network |
| `17` | **IP lookup** | Enter an IP or host and pull everything public about it — location, ISP, ASN, timezone, reverse DNS and proxy/hosting flags |
| `18` | **Proxy checker** | Paste a list or load a file and test every proxy at once — handles `host:port`, `host:port:user:pass` and `user:pass@host:port`, and shows which ones are **alive** (with latency) and which are **dead** (a captive-portal "200" is reported dead, not alive). **HTTP/HTTPS only** — SOCKS proxies are read but not tested |
| `19` | **Link scanner** | Check a suspicious link for phishing/scam traits **before you open it**. **URL-only by default** — the link is never opened, so a targeted phishing sender can't tell you looked. Flags look-alike brand names, raw IPs, punycode, missing HTTPS, odd TLDs, shorteners and more, then gives a clear verdict: a borrowed brand name alone is "low risk", together with any other sign it becomes "be careful". Following the redirect chain is **opt-in** (it does open the link, with a clear warning) |

**Security**

| | Module | What it does |
|:---:|---|---|
| `20` | **Driver check** | Compares your drivers with [Microsoft's list of vulnerable drivers](https://learn.microsoft.com/windows/security/application-security/application-control/app-control-for-business/design/microsoft-recommended-driver-block-rules). The list is downloaded, the comparison happens on your PC |
| `21` | **Wi-Fi guard** | Warns when the same Wi-Fi name appears with different protection (an "evil twin"), once or every minute, and turns random hardware addresses (MAC) on or off |
| `22` | **Sandbox** | Opens a suspicious `.exe`, `.msi` or script in **Windows Sandbox** instead of on your real system, also from the right-click menu. Only a copy of that one file goes in, without internet unless you allow it. Needs Windows Pro, Enterprise or Education |
| `23` | **Cam/mic alert** | Shows which apps used the camera or microphone and tells you as soon as one turns them on |
| `24` | **VPN kill switch** | Blocks the internet through the Windows firewall the moment your VPN drops, until you allow it again (needs administrator rights) |

**Stay up to date:** the **Update** button checks GitHub for the newest release and, when one is ready, updates the app with **one click** — plus a small banner on start when an update is waiting.

**What's new, in-app:** the 🔔 bell next to the title opens the full version history as **collapsible tabs** — the version you're running is open by default, and you can expand any older version to read what changed.

**Make it yours:** 4 languages (English · Deutsch · Español · Français) · **13 color schemes** · **light & dark mode** · monospace fonts · size 85–120 % · **favorites bar** · **module search** · matrix boot animation · smooth menu animations · settings right in the menu · optional **start with Windows**.

---

## ▌ Screenshots

<table>
  <tr>
    <td align="center"><img src="screenshots/terminal.png" alt="Terminal"><br><sub><b>Terminal</b> — real PowerShell/CMD in tabs, with live output</sub></td>
    <td align="center"><img src="screenshots/tasks.png" alt="Task manager"><br><sub><b>Task manager</b> — CPU, RAM, GPU, camera, mic and internet per app</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/connections.png" alt="Connections"><br><sub><b>Connections</b> — which programs talk to the internet</sub></td>
    <td align="center"><img src="screenshots/linkscan.png" alt="Link scanner"><br><sub><b>Link scanner</b> — phishing check with a verdict</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/wifi.png" alt="Wi-Fi guard"><br><sub><b>Wi-Fi guard</b> — spots copied networks, random MAC</sub></td>
    <td align="center"><img src="screenshots/drivers.png" alt="Driver check"><br><sub><b>Driver check</b> — against Microsoft's list</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/sandbox.png" alt="Sandbox"><br><sub><b>Sandbox</b> — open suspicious files in Windows Sandbox</sub></td>
    <td align="center"><img src="screenshots/camguard.png" alt="Cam/mic alert"><br><sub><b>Cam/mic alert</b> — who used camera and microphone</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/killswitch.png" alt="VPN kill switch"><br><sub><b>VPN kill switch</b> — no VPN, no internet</sub></td>
    <td align="center"><img src="screenshots/foldersize.png" alt="Folder sizes"><br><sub><b>Folder sizes</b> — what fills your drive, level by level</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/system.png" alt="System info"><br><sub><b>System info</b> — CPU/RAM usage, GPU + driver, temps</sub></td>
    <td align="center"><img src="screenshots/ram.png" alt="RAM cleaner"><br><sub><b>RAM cleaner</b> — empties the standby memory</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/proxychecker.png" alt="Proxy checker"><br><sub><b>Proxy checker</b> — alive vs dead, with latency</sub></td>
    <td align="center"><img src="screenshots/iplookup.png" alt="IP lookup"><br><sub><b>IP lookup</b> — location, ISP, ASN, flags</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/download.png" alt="Download"><br><sub><b>Download</b> — MP3 / MP4 up to 4K</sub></td>
    <td align="center"><img src="screenshots/convert.png" alt="Convert"><br><sub><b>Convert</b> — video/audio → MP3</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/settings.png" alt="Settings"><br><sub><b>Settings</b> — in the menu, 13 schemes & light mode</sub></td>
    <td align="center"><img src="screenshots/whatsnew.png" alt="What's new"><br><sub><b>What's new</b> — the 🔔 bell, all versions in tabs</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/backup.png" alt="Backup"><br><sub><b>Backup</b> — save & restore your data</sub></td>
    <td align="center"><img src="screenshots/cleanup.png" alt="Cleanup"><br><sub><b>Cleanup</b> — empty folders and old temp files</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/notes.png" alt="Notes"><br><sub><b>Notes</b></sub></td>
    <td align="center"><img src="screenshots/network.png" alt="Network"><br><sub><b>Network</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/duplicates.png" alt="Duplicates"><br><sub><b>Duplicates</b></sub></td>
    <td align="center"><img src="screenshots/sort.png" alt="Sort folder"><br><sub><b>Sort folder</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/largest.png" alt="Largest files"><br><sub><b>Largest files</b></sub></td>
    <td align="center"><img src="screenshots/checksum.png" alt="Checksum"><br><sub><b>Checksum</b></sub></td>
  </tr>
</table>

---

## ▌ Get started

**Just use it:** download `Multitool.exe` from the [latest release](https://github.com/l53s/windows-multitool/releases/latest) and start it — one file, no install.

### Verify your download

Open PowerShell in your download folder and compare the result with the SHA256 in the release notes (or in `Multitool.exe.sha256`):

```powershell
Get-FileHash .\Multitool.exe -Algorithm SHA256
```

### Build it yourself

> **Only requirement:** [Python 3.11 or newer](https://www.python.org/downloads/). Tick **"Add python.exe to PATH"** during setup.

```
[1]  On the latest release, download "Source code (zip)" under Assets and extract it
[2]  Double-click  build_exe.bat
[3]  Press  Y
[+]  Done. Multitool.exe opens in the dist folder
```

`build_exe.bat` sets everything up for you: it installs what the tool needs, grabs **yt-dlp** and downloads **ffmpeg** once (and caches both for next time) and builds it straight into `Multitool.exe`, then opens the folder. The Media module works out of the box — nothing is installed system-wide and nothing is added to your PATH.
After that just double-click `Multitool.exe`, or right-click it → **Pin to Start** so you never have to open the folder again. From then on the app can update itself with one click.

> 💡 **Tip:** just testing changes? Run `pythonw main.py` for an instant start — no build needed. And `build_exe.bat update` forces the newest yt-dlp/ffmpeg when you actually want to refresh them.

<details>
<summary><b>Run from source without building</b></summary>

```bat
python -m pip install --user -r requirements.txt
pythonw main.py
```

For the Media module you also need `ffmpeg` on your PATH (or next to the script, with its DLLs). The built `.exe` bundles it for you.
YouTube also needs a JavaScript runtime, see below.
</details>

### 🎬 YouTube and JavaScript

YouTube only gives out all formats to somebody who can run its scripts. yt-dlp needs a JavaScript runtime for that, best [Deno](https://deno.com) ; Node.js 22+, Bun and QuickJS work too. The **Download** page tells you if none is found and gets Deno with one click, only for the Multitool: one fixed version from GitHub (42 MB), checked against the SHA256 in the source code. If you prefer to install it yourself: `winget install DenoLand.Deno`. For the login use **Firefox**: Chrome, Edge, Brave and Opera don't let other programs read their cookies on Windows.

---

## ▌ Settings

Behaviour is saved the moment you change it; only look and language need **Apply**.

| Section | What you can set |
|---|---|
| **Appearance** | 13 color schemes with a live preview, light mode, font, size (85–120 %), density (comfortable / compact), animation speed (follows Windows until you choose), language (English, Deutsch, Español, Français) |
| **Start** | page to open at start, boot animation, remember window size and position, start with Windows |
| **Terminal** | CMD or PowerShell, remember the last 200 commands (off by default, because they are stored unencrypted), keep output between runs |
| **Behaviour** | which actions ask first, taskbar flash or sound when a long job is done, tooltips, prepare pages in the background, clock |
| **Updates** | check at start, check now |
| **Shortcuts** | the list of keys below |
| **Danger zone** | uninstall |

## ▌ Keyboard shortcuts

| Keys | What they do |
|---|---|
| `Ctrl+K` / `Ctrl+F` | search modules (`↑` `↓` to choose, `Enter` to open, `Esc` to clear) |
| `Ctrl+1` … `Ctrl+9` | open a module by its position in the sidebar, favorites first |
| `Ctrl+Tab` / `Ctrl+Shift+Tab` | next / previous module |
| `Alt+←` | back to the page before |
| `Ctrl+,` / `F1` | settings / what's new |
| `Enter` | run the page's action from an input field |
| `Ctrl+Enter` | apply the settings, check proxies, save a terminal shortcut |
| `Ctrl+L` | clear the terminal |
| `Ctrl+C` | terminal: stop the running program (with a selection: copy) |
| `Ctrl+T` / `Ctrl+W` | terminal: open / close a tab (also: middle mouse button) |
| `Ctrl+PgUp` / `Ctrl+PgDn` | terminal: previous / next tab |

---

## ▌ Safe by design

| | |
|---|---|
| 🔒 **Local only** | No account, no telemetry, no ads, no background services. The only automatic network call is a quick **update check** a moment after start — turn it off with "Check for updates on start" in Settings. Actually **installing** an update only ever happens when you press the button |
| 🌐 **When it goes online** | The app goes online for: the startup **update check** (on by default, switchable in Settings), and when you press a button — **Network** (`api.ipify.org`, `speed.cloudflare.com`, fallbacks `proof.ovh.net` / `speedtest.tele2.net`), **IP lookup** (`ip-api.com`, over plain HTTP: its free service has no HTTPS, so your network can see which address you look up), **Proxy checker** (tests the proxies you paste), **Media download** (yt-dlp fetches the link you paste), **Driver check** (downloads Microsoft's block list from `aka.ms`) **Get Deno** (`github.com`, after you confirm) and **Update** (downloads the verified new version after you confirm) |
| 🛡️ **Link scanner stays quiet** | By default it only analyses the URL and **never opens the link**, so a targeted phishing link can't confirm you looked. Following redirects (which does open the link) is opt-in and clearly warned |
| 🏦 **No false "all clear"** | Hundreds of regional Sparkasse banks have names like `sparkasse-<town>.de`, and anyone can register one. Only a short list of verified addresses counts as clean; every other one is marked "can't be verified", and names with words like *online*, *tan* or *service* are flagged as a possible imitation |
| ✅ **Verified updates** | The one-click update downloads the new `.exe` and checks its **SHA256** against the checksum published with the release. No match, no checksum → it won't install and sends you to the release page instead |
| 🖥️ **Terminal is yours** | The in-app terminal runs only the commands **you** type; Administrator mode is off until you turn it on and confirm the Windows prompt |
| 🔌 **Kill switch, honestly** | It reacts within about a second, not before the first packet, and only works while the Multitool is open. If Windows doesn't say for five seconds whether the VPN is up, it blocks too. The block is one outbound firewall rule named `l53s Multitool Kill Switch`; it stays until you press **Allow internet**, also after a restart. Uninstalling removes it |
| 👀 **Watchers are opt-in** | The camera/microphone alert, the Wi-Fi watch and the right-click entry are off until you turn them on. They only run while the Multitool is open |
| ✋ **Asks first** | `build_exe.bat` shows exactly what it installs and downloads and waits for **Y**. Files are only moved or deleted after a confirmation, and the task manager never ends a program at once without asking |
| ♻️ **Recycle Bin** | Duplicates go to the Recycle Bin, and you can't select every copy of a file. USB sticks and network drives often have no Recycle Bin — there Windows warns you before anything is deleted for good, and saying no simply cancels |
| 🧹 **Careful cleanup** | "Empty folders" never looks into Git repositories, dot-folders, hidden/system folders or folders that are links to another place, so it can't break a project |
| 💾 **Backup** | Export your notes and settings to a `.zip` and restore them in a new version. The backup is checked completely before anything is replaced, only the tool's own files are read, and what was there before is kept in `multitool_before_restore.zip` |
| ⚙️ **Optional autostart** | Off by default. Turn it on in Settings to launch with Windows; turn it back off any time |
| 📁 **Your data** | Everything lives in `%APPDATA%\l53s\`. Look and language (`settings.json`, `language.txt`) are shared by all l53s tools; what belongs to the Multitool has its own files: `multitool_notes.json` and `multitool_settings.json` (favorites, terminal shortcuts and history, recent folders, window position and all behaviour settings). Settings from older versions are moved over automatically. A backup zips these four files and an update keeps them untouched, so everything carries over. **Reset** in Settings restores only the appearance |
| 🗑️ **Uninstall** | Removes the autostart entry, the Multitool's own data files and the program files it put there itself (`Multitool.exe`, its checksum, the help text). It lists exactly those files first, and Deno if the Multitool has downloaded it (`%APPDATA%\l53s\deno`). The folder is only removed if it is **empty** afterwards, so other files next to the exe are safe. Your source code, backups and the look shared with other l53s tools are never touched |

---

## ▌ Virus scanners & SmartScreen

`Multitool.exe` is an **unsigned PyInstaller build**, and it bundles a proxy checker, an admin-capable terminal, a self-updater and an optional autostart entry. That mix is exactly what triggers **false positives** in some antivirus tools and a **Windows SmartScreen "unknown publisher"** prompt on first launch. It does not mean the file is malicious — it means it isn't code-signed (a signing certificate costs money a hobby project doesn't have).

What you can do:
- **Build it yourself** from source with `build_exe.bat` — then the `.exe` is one you made on your own machine.
- **Verify the download**: every release publishes the `.exe`'s **SHA256**. `build_exe.bat` prints it and also writes `dist\Multitool.exe.sha256`; compare it with the release, or let the one-click updater check it for you.
- On the SmartScreen prompt, choose **More info → Run anyway** if you trust the source.
- If your AV quarantines it, that's a false positive you can report to your AV vendor.

> 🔐 **For the maintainer:** keep **2FA on the GitHub account** and publish a `SHA256SUMS` file (or put the hash in the notes) with every release — see [RELEASING.md](RELEASING.md). The updater refuses anything without a matching checksum.

---

## ▌ Under the hood

```
build_exe.bat      one-click setup and build (asks before doing anything)
main.py            starts the app
pages.py           most of the modules
guard_pages.py     the security and monitoring modules and their watchers
guard.py           the work behind them: drivers, Wi-Fi, sandbox, kill switch, …
core.py            the actual work: files, network, system, backup, updates
media.py           media download (yt-dlp) and conversion (ffmpeg)
strings.py         all texts in 4 languages
l53s_ui/           the l53s design kit, reusable for other tools
requirements.txt   the packages; requirements-release.txt has the exact versions of a release
assets/            files copied next to the exe
tests/             unit tests for the core logic (python -m unittest discover -s tests)
tools/             ui_check: compares the screen while scrolling with a full repaint (Windows)
```

Built with Python and [customtkinter](https://github.com/TomSchimansky/CustomTkinter), packed with [PyInstaller](https://pyinstaller.org). Media uses [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [ffmpeg](https://github.com/BtbN/FFmpeg-Builds) (GPL build, bundled into the exe).

---

## ▌ A note from the developer

This tool is built and maintained by **one person** — me, **l53s** — in my free time. I test everything as well as I can, but because it's a one-person project, **bugs can still slip through. Sorry in advance if something doesn't work the way it should.**

I'd genuinely love your input: I'm **open to new ideas** and I'm **happy to look into bug fixes** so the tool keeps getting better and works well for everyone. The quickest way to reach me is Discord:

> 💬 **Discord: `l53s`**

Found a bug, have a feature idea, or just want to say hi? Send me a message — every bit of feedback helps shape the next version. Thanks for trying it out! 🙌

---

<div align="center">

```
[+] made by l53s  ·  Discord: l53s
```

MIT License · see [LICENSE](LICENSE)

⭐ If this tool helped you, a star helps others find it.

</div>
