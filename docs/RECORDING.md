# Recording the demo GIF

Goal: a 10–15 second GIF at the top of the README. Tool: [ScreenToGif](https://www.screentogif.com/) (free).

## Before

1. Open the Multitool at its default size, **1180 × 760**, with the purple color scheme and English as language.
2. Settings → Motion → **Normal**. Close other windows, so nothing private is visible.
3. In **Terminal**, check that the prompt shows nothing you don't want to publish (your Windows user name is part of the path).
4. Put a few harmless test files with two duplicates into a folder such as `C:\Demo`.

## Record

ScreenToGif → **Recorder**, 15 fps, put the frame exactly around the window. Then click in this order:

| Seconds | Click |
|---|---|
| 0–2 | **system_info**: wait until the bars move |
| 2–5 | **duplicates**: folder `C:\Demo`, press **SCAN** |
| 5–9 | **link_scanner**: paste `http://paypal-login.xyz/verify`, press **SCAN**, let the verdict show |
| 9–12 | **terminal**: type `ver`, press Enter |
| 12–14 | **settings**: click another color scheme, then **APPLY** |

## After

1. In the editor: remove pauses, then **Save as → GIF** and keep it below 8 MB (reduce to 960 px width if needed).
2. Save it as `docs/demo.gif`.
3. In `README.md`, replace the comment `<!-- demo.gif: see docs/RECORDING.md -->` with `![Demo](docs/demo.gif)`.
