<div align="center">

```
██╗     ███████╗██████╗ ███████╗
██║     ██╔════╝╚════██╗██╔════╝
██║     ███████╗ █████╔╝███████╗
██║     ╚════██║ ╚═══██╗╚════██║
███████╗███████║██████╔╝███████║
╚══════╝╚══════╝╚═════╝ ╚══════╝
███╗   ███╗██╗   ██╗██╗  ████████╗██╗████████╗ ██████╗  ██████╗ ██╗
████╗ ████║██║   ██║██║  ╚══██╔══╝██║╚══██╔══╝██╔═══██╗██╔═══██╗██║
██╔████╔██║██║   ██║██║     ██║   ██║   ██║   ██║   ██║██║   ██║██║
██║╚██╔╝██║██║   ██║██║     ██║   ██║   ██║   ██║   ██║██║   ██║██║
     ██║ ╚═╝ ██║╚██████╔╝███████╗██║   ██║   ██║   ╚██████╔╝╚██████╔╝███████╗
     ╚═╝     ╚═╝ ╚═════╝ ╚══════╝╚═╝   ╚═╝   ╚═╝    ╚═════╝  ╚═════╝ ╚══════╝
```

**11 tools. 1 window. Zero bloat.**
*An easy-to-use toolbox for Windows.*

![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-b26bff?style=for-the-badge&logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/python-3.9%2B-b26bff?style=for-the-badge&logo=python&logoColor=white)
![Version](https://img.shields.io/badge/version-1.1-b26bff?style=for-the-badge)
![License](https://img.shields.io/badge/license-MIT-b26bff?style=for-the-badge)

[**⬇ Download**](../../releases/latest) · [Features](#-features) · [Get started](#-get-started) · [Safety](#-safe-by-design)

</div>

---

<div align="center">

![l53s Multitool](screenshots/main.png)

</div>

## ▌ What is this?

```
l53s@multitool:~$ ./multitool --help
[*] one window for the small things you do on your PC every day
[*] find duplicates, sort downloads, check hashes, test your network
[*] download music & video, convert files, save folders you use often
[*] back up your notes and settings and carry them to the next version
[+] runs fully local · no account · no telemetry · no ads
```

## ▌ Features

The sidebar groups the 11 modules into **System · Files · Media · Network** — each group collapses with a click.

**System**

| | Module | What it does |
|:---:|---|---|
| `01` | **System info** | Live CPU, **GPU + driver status**, RAM, drives and uptime, with bars that turn yellow and red when it gets full |
| `02` | **Cleanup** | Removes empty folders and temp files older than 24 h |
| `03` | **Backup** | Saves your notes and settings to a `.zip` and restores them later — so everything carries over to the next version |

**Files**

| | Module | What it does |
|:---:|---|---|
| `04` | **Notes** | Save folders and files with a name and a note, open them in Explorer with one click |
| `05` | **Sort folder** | Sorts your messy Downloads into Images, Videos, Documents … with a preview first |
| `06` | **Duplicates** | Finds identical files by content and moves the copies you pick to the Recycle Bin |
| `07` | **Largest files** | Shows what eats your disk space, top 10 to 100 |
| `08` | **Checksum** | MD5 / SHA1 / SHA256, paste an expected hash and see instantly if it matches |

**Media**

| | Module | What it does |
|:---:|---|---|
| `09` | **Download** | Paste a YouTube (and more) link → **MP3** (128–320 kbps) or **MP4** (up to **4K**), with optional browser login for age-restricted videos |
| `10` | **Convert** | Turns local video/audio files into MP3 at the bitrate you choose |

**Network**

| | Module | What it does |
|:---:|---|---|
| `11` | **Network** | Local and public IP, ping, port check and a download speed test |

**Stay up to date:** the **Check for updates** button opens the latest release on GitHub.

**Make it yours:** 4 languages (English, Deutsch, Español, Français) · **13 color schemes** · monospace fonts · size 85–120 % · matrix boot animation

---

## ▌ Screenshots

<table>
  <tr>
    <td align="center"><img src="screenshots/system.png" alt="System info"><br><sub><b>System info</b> — CPU, GPU + driver, RAM, drives</sub></td>
    <td align="center"><img src="screenshots/download.png" alt="Media download"><br><sub><b>Download</b> — MP3 / MP4 up to 4K</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/convert.png" alt="Convert to MP3"><br><sub><b>Convert</b> — video/audio → MP3</sub></td>
    <td align="center"><img src="screenshots/backup.png" alt="Backup"><br><sub><b>Backup</b> — save & restore your data</sub></td>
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
  <tr>
    <td align="center"><img src="screenshots/cleanup.png" alt="Cleanup"><br><sub><b>Cleanup</b></sub></td>
    <td align="center"><img src="screenshots/settings.png" alt="Color schemes"><br><sub><b>13 color schemes</b></sub></td>
  </tr>
</table>

---

## ▌ Get started

> **Only requirement:** [Python 3.9+](https://www.python.org/downloads/). Tick **"Add python.exe to PATH"** during setup.

```
[1]  Download Multitool.zip from the latest release and extract it
[2]  Double-click  build_exe.bat
[3]  Press  Y
[+]  Done. Multitool.exe opens in the dist folder
```

`build_exe.bat` sets everything up for you: it installs what the tool needs, updates **yt-dlp** to the newest version, downloads **ffmpeg** once and builds it straight into `Multitool.exe`, then opens the folder. The Media module works out of the box — nothing is installed system-wide and nothing is added to your PATH.
After that just double-click `Multitool.exe`, or right-click it → **Pin to Start** so you never have to open the folder again.

<details>
<summary><b>Run from source without building</b></summary>

```bat
python -m pip install --user customtkinter yt-dlp
pythonw main.py
```

For the Media module you also need `ffmpeg` on your PATH (or next to the script). The built `.exe` bundles it for you.
</details>

---

## ▌ Safe by design

| | |
|---|---|
| 🔒 **Local only** | No account, no telemetry, no auto updates, nothing runs in the background |
| 🌐 **Internet on click only** | The app goes online only when you press a button: **Network** (`api.ipify.org`, `speed.cloudflare.com`, fallbacks `proof.ovh.net` / `speedtest.tele2.net`) and **Media download** (yt-dlp fetches the link you paste). **Check for updates** just opens the releases page in your browser |
| ✋ **Asks first** | `build_exe.bat` shows exactly what it installs and downloads and waits for **Y**. Files are only moved or deleted after a confirmation |
| ♻️ **Recycle Bin** | Duplicates go to the Recycle Bin, and you can't select every copy of a file |
| 💾 **Backup** | Export your notes and settings to a `.zip` and restore them in a new version. Restore only reads the tool's own data files — manipulated archive paths are ignored |
| 📁 **Your data** | Settings, notes and everything else live in `%APPDATA%\l53s\`. Delete the folder to reset everything |

---

## ▌ Under the hood

```
build_exe.bat      one-click setup and build (asks before doing anything)
main.py            starts the app
pages.py           the 11 modules
core.py            the actual work: files, network, system, backup
media.py           media download (yt-dlp) and conversion (ffmpeg)
strings.py         all texts in 4 languages
l53s_ui/           the l53s design kit, reusable for other tools
assets/            files copied next to the exe
```

Built with Python and [customtkinter](https://github.com/TomSchimansky/CustomTkinter), packed with [PyInstaller](https://pyinstaller.org). Media uses [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [ffmpeg](https://github.com/BtbN/FFmpeg-Builds) (GPL build, bundled into the exe).

---

<div align="center">

```
[+] made by l53s
```

MIT License · see [LICENSE](LICENSE)

</div>
