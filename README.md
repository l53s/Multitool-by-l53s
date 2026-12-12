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

**8 tools. 1 window. Zero bloat.**
*An easy-to-use toolbox for Windows.*

![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-b26bff?style=for-the-badge&logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/python-3.9%2B-b26bff?style=for-the-badge&logo=python&logoColor=white)
![Version](https://img.shields.io/badge/version-1.0-b26bff?style=for-the-badge)
![License](https://img.shields.io/badge/license-MIT-b26bff?style=for-the-badge)
[![Discord](https://img.shields.io/badge/discord-l53s-5865F2?style=for-the-badge&logo=discord&logoColor=white)](#-contact)

[**⬇ Download**](../../releases/latest) · [Features](#-features) · [Get started](#-get-started) · [Safety](#-safe-by-design) · [Contact](#-contact)

💬 **Questions, ideas or problems? Message me on Discord: `l53s`**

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
[*] save your favorite folders and jump there with one click
[+] runs fully local · no account · no telemetry · no ads
```

## ▌ Features

| | Module | What it does |
|:---:|---|---|
| `01` | **System info** | Live CPU, RAM, drives and uptime, with bars that turn yellow and red when it gets full |
| `02` | **Notes** | Save folders and files with a name and a note, open them in Explorer with one click |
| `03` | **Sort folder** | Sorts your messy Downloads into Images, Videos, Documents … with a preview first |
| `04` | **Duplicates** | Finds identical files by content and moves the copies you pick to the Recycle Bin |
| `05` | **Largest files** | Shows what eats your disk space, top 10 to 100 |
| `06` | **Checksum** | MD5 / SHA1 / SHA256, paste an expected hash and see instantly if it matches |
| `07` | **Network** | Local and public IP, ping, port check and a download speed test |
| `08` | **Cleanup** | Removes empty folders and temp files older than 24 h |

**Make it yours:** 4 languages (English, Deutsch, Español, Français) · 5 color schemes · monospace fonts · size 85–120 % · matrix boot animation

---

## ▌ Screenshots

<table>
  <tr>
    <td align="center"><img src="screenshots/system.png" alt="System info"><br><sub><b>System info</b></sub></td>
    <td align="center"><img src="screenshots/notes.png" alt="Notes"><br><sub><b>Notes</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/sort.png" alt="Sort folder"><br><sub><b>Sort folder</b></sub></td>
    <td align="center"><img src="screenshots/duplicates.png" alt="Duplicates"><br><sub><b>Duplicates</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/largest.png" alt="Largest files"><br><sub><b>Largest files</b></sub></td>
    <td align="center"><img src="screenshots/checksum.png" alt="Checksum"><br><sub><b>Checksum</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/network.png" alt="Network"><br><sub><b>Network</b></sub></td>
    <td align="center"><img src="screenshots/cleanup.png" alt="Cleanup"><br><sub><b>Cleanup</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="screenshots/boot.png" alt="Boot screen"><br><sub><b>Boot screen</b></sub></td>
    <td align="center"><img src="screenshots/settings.png" alt="Color schemes"><br><sub><b>Color schemes</b></sub></td>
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

`build_exe.bat` sets everything up for you: it installs what the tool needs, builds `Multitool.exe` and opens the folder.
After that just double-click `Multitool.exe`, or right-click it → **Pin to Start** so you never have to open the folder again.

<details>
<summary><b>Run from source without building</b></summary>

```bat
python -m pip install --user customtkinter
pythonw main.py
```
</details>

---

## ▌ Safe by design

| | |
|---|---|
| 🔒 **Local only** | No account, no telemetry, no auto updates, nothing runs in the background |
| 🌐 **Internet on click only** | Only the Network module goes online, and only when you press a button (`api.ipify.org`, `speed.cloudflare.com`, fallbacks `proof.ovh.net` / `speedtest.tele2.net`) |
| ✋ **Asks first** | `build_exe.bat` shows exactly what it installs and waits for **Y**. Files are only moved or deleted after a confirmation |
| ♻️ **Recycle Bin** | Duplicates go to the Recycle Bin, and you can't select every copy of a file |
| 📁 **Your data** | Settings and notes live in `%APPDATA%\l53s\`. Delete the folder to reset everything |

---

## ▌ Under the hood

```
build_exe.bat      one-click setup and build (asks before doing anything)
main.py            starts the app
pages.py           the 8 modules
core.py            the actual work: files, network, system
strings.py         all texts in 4 languages
l53s_ui/           the l53s design kit, reusable for other tools
assets/            files copied next to the exe
```

Built with Python and [customtkinter](https://github.com/TomSchimansky/CustomTkinter), packed with [PyInstaller](https://pyinstaller.org).

---

## ▌ Contact

```
l53s@multitool:~$ ./contact --discord
[+] discord: l53s
```

Questions, ideas for new features or problems with the tool?
Add **`l53s`** on Discord and send me a message. I read everything and I am happy about feedback.

---

<div align="center">

```
[+] made by l53s
[+] discord: l53s
```

MIT License · see [LICENSE](LICENSE)

</div>
