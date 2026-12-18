#!/usr/bin/env python3
"""
One-command installer for antigravity-native-voice.
Steps:
  1. Checks Python / Windows environment & ffmpeg availability.
  2. Installs Python dependencies from requirements.txt.
  3. Downloads & extracts SenseVoiceSmall int8 ONNX model (~158MB archive).
  4. Generates config.json (preserving any user customizations).
  5. Safely merges PreInvocation hook into ~/.gemini/config/hooks.json.
  6. Optionally creates Windows Startup shortcut (--startup) and launches HUD (--launch).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
MODELS_DIR = REPO_ROOT / "models"
MODEL_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09"
MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    f"{MODEL_NAME}.tar.bz2"
)
HOOK_NAME = "antigravity-native-voice-archiver"


def step(msg: str):
    print(f"\n==> {msg}")


def install_deps():
    step("Installing Python dependencies")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(REPO_ROOT / "requirements.txt")])


def check_ffmpeg():
    step("Checking ffmpeg")
    ff = shutil.which("ffmpeg")
    if ff:
        print(f"Found ffmpeg: {ff}")
        return ff
    print(
        "[WARNING] ffmpeg was not found on PATH.\n"
        "Install it quickly on Windows via:\n"
        "    winget install Gyan.FFmpeg\n"
        "Then restart your terminal or set `ffmpeg_path` in config.json."
    )
    return ""


def download_model():
    step("Checking offline SenseVoiceSmall int8 ONNX model")
    target_dir = MODELS_DIR / MODEL_NAME
    if (target_dir / "model.int8.onnx").is_file() and (target_dir / "tokens.txt").is_file():
        print(f"Model already exists at {target_dir}")
        return

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    archive = MODELS_DIR / f"{MODEL_NAME}.tar.bz2"
    print(f"Downloading {MODEL_URL} (~158 MB)...")

    def _progress(block_num, block_size, total_size):
        if total_size > 0:
            pct = min(100.0, block_num * block_size * 100.0 / total_size)
            print(f"\r  Progress: {pct:5.1f}%", end="", flush=True)

    urllib.request.urlretrieve(MODEL_URL, archive, reporthook=_progress)
    print("\nExtracting archive...")
    with tarfile.open(archive, "r:bz2") as tf:
        tf.extractall(MODELS_DIR)
    archive.unlink(missing_ok=True)
    print(f"Model ready at {target_dir}")


def write_config(ffmpeg_path: str):
    step("Writing config.json")
    cfg_path = REPO_ROOT / "config.json"
    example_path = REPO_ROOT / "config.example.json"
    cfg = json.loads(example_path.read_text(encoding="utf-8"))
    if cfg_path.is_file():
        try:
            cfg.update(json.loads(cfg_path.read_text(encoding="utf-8")))
        except Exception:
            pass
    if not cfg.get("archive_dir"):
        cfg["archive_dir"] = str(Path.home() / "VoiceArchive")
    if ffmpeg_path and not cfg.get("ffmpeg_path"):
        cfg["ffmpeg_path"] = ffmpeg_path
    pyw = Path(sys.executable).with_name("pythonw.exe")
    if pyw.is_file():
        cfg["pythonw_path"] = str(pyw)
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {cfg_path}")


def install_hook():
    step("Registering Antigravity global PostInvocation hook (~/.gemini/config/hooks.json)")
    hooks_path = Path.home() / ".gemini" / "config" / "hooks.json"
    hooks_path.parent.mkdir(parents=True, exist_ok=True)

    data = {}
    if hooks_path.is_file():
        try:
            data = json.loads(hooks_path.read_text(encoding="utf-8"))
        except Exception as e:
            backup = hooks_path.with_suffix(".json.bak")
            shutil.copy2(hooks_path, backup)
            print(f"[WARNING] Existing hooks.json had parse error ({e}); backed up to {backup}")
            data = {}

    hook_script = REPO_ROOT / "src" / "pre_invocation_hook.py"
    py_exe = sys.executable
    cmd = f'"{py_exe}" -X utf8 "{hook_script}"' if (" " in str(py_exe) or " " in str(hook_script)) else f"{py_exe} -X utf8 {hook_script}"

    data[HOOK_NAME] = {
        "enabled": True,
        "PostInvocation": [
            {
                "type": "command",
                "command": cmd,
                "timeout": 25,
            }
        ],
    }
    hooks_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Merged PostInvocation hook `{HOOK_NAME}` into {hooks_path}")


def register_startup():
    step("Creating Windows Startup shortcut")
    startup = Path(os.environ["APPDATA"]) / r"Microsoft\Windows\Start Menu\Programs\Startup\AntigravityNativeVoice.lnk"
    vbs = str(REPO_ROOT / "scripts" / "start_silent.vbs")
    ps = (
        f'$ws=New-Object -ComObject WScript.Shell;'
        f'$s=$ws.CreateShortcut("{startup}");'
        f'$s.TargetPath="wscript.exe";'
        f'$s.Arguments="""{vbs}""";'
        f'$s.WorkingDirectory="{REPO_ROOT}";'
        f'$s.Save()'
    )
    subprocess.check_call(["powershell", "-NoProfile", "-Command", ps])
    print(f"Created {startup}")


def launch_app():
    step("Launching Antigravity Native Voice in background")
    vbs = str(REPO_ROOT / "scripts" / "start_silent.vbs")
    subprocess.Popen(["explorer.exe", vbs])
    print("Launched! Look for the blue microphone icon in your Windows system tray and hold F8 to speak.")


def main():
    parser = argparse.ArgumentParser(description="Install antigravity-native-voice")
    parser.add_argument("--skip-deps", action="store_true", help="Skip pip install")
    parser.add_argument("--skip-model", action="store_true", help="Skip SenseVoiceSmall model download")
    parser.add_argument("--skip-hook", action="store_true", help="Skip ~/.gemini/config/hooks.json registration")
    parser.add_argument("--startup", action="store_true", help="Enable auto-start on Windows login")
    parser.add_argument("--launch", action="store_true", help="Launch background tray app after install")
    args = parser.parse_args()

    if not args.skip_deps:
        install_deps()
    ff = check_ffmpeg()
    if not args.skip_model:
        download_model()
    write_config(ff)
    if not args.skip_hook:
        install_hook()
    if args.startup:
        register_startup()
    if args.launch:
        launch_app()

    print(
        "\n==================================================\n"
        "Installation complete!\n"
        "Start manually anytime:  double-click scripts/start_silent.vbs\n"
        "Optional GEMINI.md tip:  tell the agent not to repeat your voice transcript in replies.\n"
        "=================================================="
    )


if __name__ == "__main__":
    main()
