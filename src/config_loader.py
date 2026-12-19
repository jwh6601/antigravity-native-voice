#!/usr/bin/env python3
"""
Zero-hardcode configuration loader for antigravity-native-voice.
All paths resolve dynamically relative to the repository root or user home.
"""
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, Set

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "config.json"
DEFAULT_MODEL_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09"

VK_MAP = {
    "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73,
    "F5": 0x74, "F6": 0x75, "F7": 0x76, "F8": 0x77,
    "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B,
    "RALT": 0xA5, "RCTRL": 0xA3, "PAUSE": 0x13, "SCROLL": 0x91,
    "CAPS": 0x14, "INSERT": 0x2D,
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "hotkey": "F8",
    "toggle_hotkey": "F9",
    "archive_dir": str(Path.home() / "VoiceArchive"),
    "target_processes": ["antigravity.exe"],
    "min_record_seconds": 0.45,
    "audio_bitrate": "64k",
    "asr_enabled": True,
    "asr_threads": 4,
    "asr_language": "auto",
    "write_sidecar_txt": True,
    "ffmpeg_path": "",
    "model_dir": "",
    "pythonw_path": "",
}


def load_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.is_file():
        try:
            user_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(user_cfg, dict):
                cfg.update(user_cfg)
        except Exception:
            pass
    return cfg


def _resolve_vk(raw_val: Any, fallback_vk: int) -> int:
    raw = str(raw_val or "").strip().upper()
    if raw in VK_MAP:
        return VK_MAP[raw]
    if raw.startswith("0X"):
        try:
            return int(raw, 16)
        except ValueError:
            pass
    return fallback_vk


def get_hotkey_vk(cfg: Dict[str, Any]) -> int:
    return _resolve_vk(cfg.get("hotkey", "F8"), VK_MAP["F8"])


def get_toggle_hotkey_vk(cfg: Dict[str, Any]) -> int:
    raw = str(cfg.get("toggle_hotkey", "F9") or "").strip().upper()
    if raw in ("", "NONE", "OFF", "DISABLED"):
        return 0
    return _resolve_vk(raw, VK_MAP["F9"])


def get_archive_root(cfg: Dict[str, Any]) -> Path:
    raw = str(cfg.get("archive_dir") or "").strip()
    if not raw:
        return Path.home() / "VoiceArchive"
    return Path(os.path.expandvars(os.path.expanduser(raw)))


def get_model_dir(cfg: Dict[str, Any]) -> Path:
    raw = str(cfg.get("model_dir") or "").strip()
    if raw:
        return Path(os.path.expandvars(os.path.expanduser(raw)))
    return REPO_ROOT / "models" / DEFAULT_MODEL_NAME


def get_runtime_dir() -> Path:
    d = REPO_ROOT / ".runtime"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_cache_dir() -> Path:
    d = get_runtime_dir() / "asr_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_target_processes(cfg: Dict[str, Any]) -> Set[str]:
    procs = cfg.get("target_processes") or ["antigravity.exe"]
    return {str(p).strip().lower() for p in procs if str(p).strip()}


def find_ffmpeg(cfg: Dict[str, Any]) -> str:
    custom = str(cfg.get("ffmpeg_path") or "").strip()
    if custom and os.path.isfile(custom):
        return custom
    found = shutil.which("ffmpeg")
    if found:
        return found
    for cand in [
        Path.home() / "Tools" / "ffmpeg" / "bin" / "ffmpeg.exe",
        Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
        Path(r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"),
    ]:
        if cand.is_file():
            return str(cand)
    return "ffmpeg"


def find_pythonw(cfg: Dict[str, Any]) -> str:
    custom = str(cfg.get("pythonw_path") or "").strip()
    if custom and os.path.isfile(custom):
        return custom
    sibling = Path(sys.executable).with_name("pythonw.exe")
    if sibling.is_file():
        return str(sibling)
    return shutil.which("pythonw") or "pythonw.exe"
