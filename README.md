<p align="center"><img src="assets/icon-256.png" width="128" alt="Earshot icon"></p>

<h1 align="center">Earshot</h1>
<p align="center">Fast, accurate, private transcription for Windows. Runs OpenAI's Whisper on your own NVIDIA GPU.<br>Your audio never leaves your computer.</p>

> **Earshot is not open source. All rights reserved.** You need the owner's written permission before you use, share or sell it. To ask, [open an issue](https://github.com/unknownleaves/earshot/issues). See [LICENSE](LICENSE).

## Install

1. If you don't have it, install Python 3.12 (Earshot needs 3.10–3.13):
   ```
   winget install Python.Python.3.12
   ```
2. Open **PowerShell** and paste:
   ```
   powershell -c "irm https://raw.githubusercontent.com/unknownleaves/earshot/main/get.ps1 | iex"
   ```
   This installs Earshot to `%LOCALAPPDATA%\Earshot` and adds **Earshot** shortcuts to your Desktop and Start menu.

## Use

Open Earshot, drag in audio or video files (MP3, WAV, M4A, MP4, MOV, FLAC…), pick a model and language, and press **Transcribe**. While it works, Earshot shows a progress ring, the time left and the latest lines; **Show transcript** opens the full live transcript.
Transcripts are saved next to each file as `.txt`, `.srt` and `.vtt`.

- **Models:** Large v3 Turbo (default, accurate and fast), Large v3 (most accurate), Medium, Small, Base
- **Languages:** auto-detect or choose from ~35; optional translation to English
- **Vocabulary:** type names and terms (e.g. people and places) so Whisper spells them correctly
- Long recordings (2–3 hours+) are fine
- Uses your NVIDIA GPU, falls back to CPU automatically

## Updates

When a new version is on GitHub, Earshot shows an **Update** button in its title bar. Click it, and Earshot downloads the new version and restarts. You can also run `Update.bat` any time.

## Command line

Drag files onto `Transcribe.bat`, or run:
```
py -3.12 earshot_cli.py "C:\path\to\audio.mp3" --model large-v3-turbo --language en
```

## Licence

Copyright © 2026 unknownleaves. All rights reserved. Earshot is proprietary software. Using, copying, changing, sharing or selling it needs the owner's written permission, and unauthorised use may lead to legal action: see [LICENSE](LICENSE). Third-party components keep their own licences.
