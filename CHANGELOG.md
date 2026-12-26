# Changelog

The same texts as in the app (🔔 next to the title).

## [1.5](https://github.com/l53s/windows-multitool/releases/tag/v1.5) — 2026-12-26

### New: security

- Driver check against Microsoft's list of vulnerable drivers
- Wi-Fi guard: warns about copied networks, random hardware address
- Open suspicious programs in Windows Sandbox, also by right-click
- Message when an app turns on the camera or microphone
- VPN kill switch

### New tools

- Connections: which programs talk to the outside, which ports are open
- Folder sizes, level by level
- RAM cleaner for the standby memory
- Task manager: what is running, its CPU, RAM and GPU, who uses camera, microphone and internet, and a way to end it

### Better

- Cleanup: choose how old temp files must be, or take all
- Contact button next to the bell
- System info opens complete instead of filling in piece by piece
- Pages change with a soft fade once they are complete
- Settings in sections instead of one long page
- Terminal with several tabs: + opens one, × closes it
- Terminal is a real console now: programs with a live display, questions, Tab and the arrow keys work as in CMD and PowerShell
- Terminal: STOP button and Ctrl+C, right-click pastes
- Terminal: several pasted lines are shown before they run, and STOP and CLEAR leave open windows such as Notepad alone
- Updates show their progress, can be cancelled and say why they failed
- Asks before closing while something is still running, in the terminal too
- Download: asks before loading a whole playlist and says if YouTube needs a JavaScript runtime
- Download: gets Deno, which YouTube needs, with one click
- Convert shows its progress and keeps failed files in the list
- Texts are easier to read, above all in light mode

### Fixed

- Error "Failed to load Python DLL" when restarting after an update
- Cleanup also deletes read-only temp files and the empty folders left behind, and names the programs that use the rest
- Cleanup refuses to work if the temp folder is set to a personal folder
- System info also shows a second graphics card without a screen of its own
- Damaged or locked settings and notes are no longer replaced by empty ones
- Restoring a backup is all or nothing, and the data from before is kept
- Only one window at a time, so two can't overwrite each other's data
- Link scanner sees through fake letters and other spellings and rates every redirect
- Proxy checker no longer reports dead proxies as alive
- Checksum accepts pasted lines such as "hash  file.exe"
- Duplicates looks again before deleting and leaves changed files alone
- Duplicates skips files that are only in the cloud instead of downloading them
- Download: a single video is no longer taken for a playlist

## [1.4](https://github.com/l53s/windows-multitool/releases/tag/v1.4) — 2026-12-23

### Safer by default

- Link scanner no longer opens the link (URL-only); following redirects is now optional with a clear warning
- Updates verify a SHA256 checksum before installing
- Cleanup lists the temp files before deleting them

### Stability & safety fixes

- Uninstall never deletes your source code or other l53s tools' data; shows the exact path first
- Sort/Cleanup skip hidden, system and in-progress files; empty field no longer means the current folder
- Recycle Bin warns before a permanent delete (USB/network); follows links safely
- Fewer link-scanner false positives; updates & downloads no longer freeze the window
- System info much lighter (no constant PowerShell); terminal UTF-8 and colors fixed
- Removed a duplicate text key; added tests for the core logic

### Fixes from the second review

- Downloads: 4K and 1440p now really arrive in that resolution
- Link scanner spots names like paypalsecure.com and short or hex IP addresses, without alarms on real sites such as savings banks
- Uninstall deletes only its own files; the folder goes only if it is empty
- Favorites and shortcuts have their own Multitool settings file
- Terminal: shows CMD's real prompt and works with programs that ask for input
- Cleanup leaves Git repositories, hidden folders and links to other folders alone
- Drives: network drives, plugged-in and removed drives show up live

### Polish

- Smoother page and sidebar animations; speed adjustable or off
- In-app dialogs and notifications instead of Windows boxes
- Long jobs can be cancelled; output no longer jumps while you scroll
- Remembers window, last page, folders and terminal commands
- Keyboard shortcuts, tooltips, click to copy
- New settings: density, start page, notifications and more
- Safer Sparkasse check: unknown regional names are no longer called clean

## [1.3](https://github.com/l53s/windows-multitool/releases/tag/v1.3) — 2026-12-20

### New

- IP lookup, proxy checker, link scanner
- Module search, favorites
- Terminal: embedded, ANSI colors, UTF-8
- Terminal shortcuts, direct typing, admin mode
- Faster builds

## [1.2](https://github.com/l53s/windows-multitool/releases/tag/v1.2) — 2026-12-18

### Polish + new

- White mode (light theme)
- System info: GPU + driver, usage, temperatures
- Settings in the menu, apply button, loading screen
- Autostart + uninstall, update system, what's-new bell
- ffmpeg bundled & cached; various fixes

## [1.1](https://github.com/l53s/windows-multitool/releases/tag/v1.1) — 2026-12-16

### Big rework

- Brand-new design, grouped sidebar
- 13 color schemes + settings (font, scaling, boot screen)
- Multilingual: EN, DE, ES, FR
- New: Download (YouTube to MP3/MP4), Convert, Backup

## [1.0](https://github.com/l53s/windows-multitool/releases/tag/v1.0) — 2026-12-12

### 8 tools, first version - fully local, no account

- System info, cleanup
- Notes, sort folder, duplicates, largest files, checksum
- Network (IP, ping, port, speed test)
