<div align="center">

# 🎙️ Antigravity Native Voice

**Stop feeding STT typos to a native multimodal AI.**  
Hold `F8` to send **raw voice audio** directly to [Google Antigravity](https://antigravity.google) (or any native-audio multimodal client) — preserving every laugh, whisper, sigh, pause, and sarcasm — while an offline local ASR + `PostInvocation` lifecycle hook silently archives a **verbatim, `/compact`-proof transcript** *after* the model finishes listening, in **<10ms** with **zero subtitle distraction** and **zero reply clutter**.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform: Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)](#requirements)
[![ASR: Offline SenseVoice](https://img.shields.io/badge/ASR-Offline%20SenseVoiceSmall-2EA44F.svg)](#benchmarks)
[![Hook Latency](https://img.shields.io/badge/Hook%20Cache%20Hit-~7ms-8A2BE2.svg)](#benchmarks)

[English](README.md) · [简体中文](README_CN.md)

</div>

---

## Why This Exists

Almost every voice tool for AI coding IDEs falls into one of two traps:
1. **Traditional STT Dictation** (`Whisper -> paste text`): Strips away tone, hesitation, irony, and emphasis — and routinely mangles technical terms (e.g., turning *"Codex"* into *"Claude"*).
2. **Realtime Duplex Voice Chat**: Fun for casual brainstorming, terrible for reviewing diffs, previewing before sending, or blending into long asynchronous engineering threads.

Native multimodal models (like Gemini) can **actually hear raw audio natively**, with zero tool latency.  
The only real catch when sending raw `.m4a` clips in long sessions is **memory compaction**: once `/compact` runs, older audio attachments are dropped (`[Attachment omitted]`), causing the agent to forget what you said unless a text transcript lives in the trajectory. And asking the model to repeat your 1-minute voice note at the top of every reply pollutes clean engineering output.

**Antigravity Native Voice solves both problems with a Dual-Track Architecture.**

| Capability | Traditional STT Dictation | Realtime Voice Mode | **Antigravity Native Voice** |
| :--- | :---: | :---: | :---: |
| True tone, sarcasm, sighs & pauses heard by LLM | ❌ Lost in STT | ✅ Yes | ✅ **100% Native Audio** |
| Preview / re-listen / cancel before sending | ⚠️ Edit typos | ❌ Live stream | ✅ **Pastes draft card, never auto-sends** |
| Survives `/compact` & full-text transcript search | ✅ Text | ❌ Fragile | ✅ **Silent folded `systemMessage` archive** |
| Zero transcript spam in assistant's visible reply | ✅ Clean | ✅ Clean | ✅ **0 characters repeated** |
| Works in async coding / diff / multi-turn sessions | ✅ Yes | ❌ Awkward | ✅ **Seamless** |
| Extra cloud ASR API cost | Often | Always | ✅ **$0 (100% Offline CPU ONNX)** |

---

## Dual-Track Architecture

```mermaid
flowchart LR
    U["Hold F8 & Speak"] --> R["AGYVoiceInput (Win32 HUD)"]
    R -- "Release F8" --> E["ffmpeg 64kbps mono .m4a<br/>Permanent Archive"]
    E --> C["Track A: Win32 CF_HDROP<br/>Auto Ctrl+V (NEVER Enter)"]
    C --> A["Antigravity Input Box<br/>Previewable Audio Card"]
    A -- "User presses Enter" --> M["Native Multimodal LLM<br/>Hears 100% Raw Voice & Emotion"]

    E -. "Background Thread<br/>(while you preview)" .-> S["Track B: Warm SenseVoiceSmall<br/>Offline ONNX (30x+ RT on CPU)"]
    S -. "SHA256 Keyed Cache<br/>+ companion .txt" .-> K[("SHA256 Cache")]
    M -- "PostInvocation Hook<br/>(after 100% raw blind listening)" --> H["pre_invocation_hook.py<br/>~7ms Pure-Stdlib Cache Hit"]
    K --> H
    H --> T["Injects Collapsible systemMessage<br/>+ voice_index.jsonl (/compact-proof)"]
```

### Key Engineering Highlights
- **Zero-Subtitle Blind Listening (`PostInvocation` v1.2)**: Injecting a transcript *before* the model hears your voice causes a subtle *"Subtitle Distraction Effect"* — multimodal attention naturally leans on easy text and misses faint whispers or micro-pauses. By firing on **`PostInvocation`**, the model listens to your raw `.m4a` with **zero text transcript in view** on the active turn (also physically eliminating any same-turn conflict between raw audio and ASR typos), then silently writes the folded transcript into the trajectory ~7ms after replying.
- **0ms Perceived Hook Latency**: Because Antigravity preserves uploaded `.m4a` bytes verbatim (identical SHA256 to your local archive), the background daemon pre-transcribes your clip *while you glance at the attachment card*. When `PostInvocation` runs, it hits the SHA256 cache using pure Python stdlib without even importing ONNX (~7ms total).
- **Zero Emotion Bias & Low-Trust Safety Envelope**: Local ASR emotion tags are **never** injected into the model prompt so the native multimodal LLM judges tone and prosody purely from your raw voice. Archived transcripts are wrapped inside `<voice_archive_transcript trust="low" purpose="archival_search_only">` with explicit conflict precedence.
- **Persistent Audio Replay Index (`voice_index.jsonl`, v1.1)**: Every voice turn appends a lightweight record (`conversation_id`, `step_index`, `sha256`, `audio_path`, `text`) to `<archive_dir>/voice_index.jsonl`, and embeds `audio_path` in the folded metadata so agents can actively search or re-listen to historical audio even after `/compact`.
- **Never Truncates Long Rants**: Audio longer than 28 seconds is automatically sliced at lowest-RMS silence valleys (`18s–28s` search window) before feeding `SenseVoiceSmall`, so 1–3 minute voice notes transcribe cleanly end-to-end.
- **Anti-Mis-Paste Guard**: Only simulates `Ctrl+V` when a whitelisted process (`antigravity.exe` by default) is in the foreground. In any other app (WeChat, Slack, games), it quietly copies the `.m4a` to the clipboard without pasting.
- **Zero-Tkinter Native Win32 HUD**: Uses `UpdateLayeredWindow` + 2x supersampled Pillow rendering for a crisp, click-through, focus-safe floating glass pill with a 12-bar live audio equalizer and low-mic warning.
- **Windows UTF-8 Pipe Immunity**: Emits pure 7-bit ASCII escaped JSON (`ensure_ascii=True` + `-X utf8`) from the hook so Windows CP936/GBK pipes never break Antigravity's strict protojson parser.

---

## Benchmarks

Measured on a **laptop CPU with no discrete GPU** (AMD Ryzen 7 7840HS, 4 ONNX threads, `SenseVoiceSmall` int8):

| Clip Duration | Auto Silence-Valley Chunks | Offline Pre-ASR Time | Real-Time Factor | `PreInvocation` Hook (Cache Hit) |
| :---: | :---: | :---: | :---: | :---: |
| **21.3s** | 1 | **~0.75s** | ~28x | **~7ms** |
| **44.8s** | 2 | **1.56s** | ~29x | **7ms** |
| **60.5s** | 3 | **1.85s** | **32.7x** | **~13ms** |
| **77.4s** | 4 | **2.29s** | **33.8x** | **~10ms** |

---

## Quick Start (Windows 10 / 11)

### Requirements
- Windows 10/11 (x64)
- Python 3.10+ (3.12 recommended)
- `ffmpeg` on `PATH` (install quickly via `winget install Gyan.FFmpeg`)

### 1. Clone & One-Command Install

```powershell
git clone https://github.com/jwh6601/antigravity-native-voice.git
cd antigravity-native-voice
python install.py --startup --launch
```

`install.py` automatically:
1. Installs Python dependencies (`sounddevice`, `pillow`, `pystray`, `sherpa-onnx`, `numpy`).
2. Downloads & extracts the offline `SenseVoiceSmall` int8 ONNX model (~158 MB archive).
3. Generates `config.json` with auto-detected paths.
4. Safely merges the `PreInvocation` hook into `~/.gemini/config/hooks.json` (preserving any existing hooks).
5. Optionally registers Windows startup (`--startup`) and launches the background tray daemon (`--launch`).

### 2. Optional: Add One Line to `~/.gemini/config/GEMINI.md`

To ensure the model never wastes tokens repeating your audio transcript in its visible reply:

```markdown
- **Silent Native Voice Archiving**: When I send an audio attachment, a global `PreInvocation` hook automatically archives the verbatim transcript in a collapsible `systemMessage`. Do NOT repeat or transcribe my audio in your reply — understand my raw voice directly and respond naturally.
```

### 3. Use It!
1. Focus Antigravity's chat input box.
2. Choose either recording mode (press `ESC` anytime while recording to cancel cleanly):
   - **Push-to-Talk (`F8`)**: Hold `F8` to speak, release to paste (ideal for quick replies).
   - **Hands-Free Toggle (`F9`)**: Tap `F9` once to start recording, scroll docs/code freely with both hands, then tap `F9` again to paste (ideal for code reviews & long specs).
3. The `.m4a` attachment card pastes into the input box. Preview if you want, then press **Enter** to send.

Right-click the blue microphone icon in the Windows system tray anytime to open your voice archive, re-copy the last clip, or toggle auto-start.

---

## Works Across Native-Audio Multimodal Clients (Verified!)

The core recorder, offline ASR, and clipboard auto-paste layers are **agent-agnostic** — only the `PreInvocation` hook is Antigravity-specific.

**Verified working natively today with:**
- **Google Antigravity (Gemini)** — full dual-track PTT + 7ms `PreInvocation` archival hook
- **ChatGPT Desktop / Web (e.g., GPT Astra 6.3)** — direct `.m4a` paste & native audio listening verified end-to-end
- **Gemini Web / Google AI Studio** — direct `.m4a` paste into browser input boxes

Simply add your preferred desktop app or browser process to `target_processes` in `config.json`:

```json
{
  "hotkey": "F8",
  "archive_dir": "D:\\VoiceArchive",
  "target_processes": [
    "antigravity.exe",
    "chrome.exe",
    "msedge.exe"
  ],
  "asr_enabled": true,
  "asr_threads": 4
}
```

Supported hotkey names include `F1`–`F12`, `RALT`, `RCTRL`, `PAUSE`, `SCROLL`, `CAPS`, `INSERT`, or any hex Windows Virtual-Key code (e.g. `"0x77"`).

---

## Project Structure

```text
antigravity-native-voice/
├── install.py                  # One-command installer & hooks.json merger
├── config.example.json         # User-customizable configuration template
├── requirements.txt            # Minimal Python dependencies
├── scripts/
│   └── start_silent.vbs        # Zero-console dynamic launcher (zero hardcoded paths)
├── src/
│   ├── config_loader.py        # Dynamic path & hotkey config loader
│   ├── agy_voice_input.pyw     # Win32 Layered HUD + PTT recorder + CF_HDROP + Tray + Pre-ASR
│   ├── voice_asr.py            # Offline SenseVoiceSmall + silence-valley splitter + SHA256 cache
│   └── pre_invocation_hook.py  # Antigravity PreInvocation hook (<10ms cache hit, ASCII-safe JSON)
└── tests/
    └── smoke_test.py           # Automated smoke tests for config, splitting & hook contract
```

---

## License

[MIT](LICENSE) © 2026 jwh6601
