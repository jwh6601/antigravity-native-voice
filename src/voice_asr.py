#!/usr/bin/env python3
"""
Local offline SenseVoiceSmall ASR module with:
- SHA256 disk cache & atomic lock coordination (0ms hook wait on cache hit)
- Lowest-energy silence-valley splitting (>28s) so long voice notes never truncate
- Native acoustic emotion extraction + optional companion .txt archive
"""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np

from config_loader import (
    find_ffmpeg,
    get_archive_root,
    get_cache_dir,
    get_model_dir,
    load_config,
)

EMOTION_MAP = {
    "HAPPY": "happy",
    "SAD": "sad",
    "ANGRY": "excited/emphatic",
    "NEUTRAL": "neutral",
    "FEARFUL": "tense",
    "DISGUSTED": "skeptical",
    "SURPRISED": "surprised",
}

_recognizer = None
_recognizer_lock = threading.Lock()


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _cache_file(sha: str) -> Path:
    return get_cache_dir() / f"{sha}.json"


def _lock_file(sha: str) -> Path:
    return get_cache_dir() / f"{sha}.lock"


def read_cache_only(audio_path: str, wait_lock_sec: float = 8.0) -> Optional[Dict]:
    """Read cached transcript by file SHA256, waiting briefly if background pre-ASR is running."""
    if not os.path.isfile(audio_path):
        return None
    sha = file_sha256(audio_path)
    cf = _cache_file(sha)
    if cf.is_file():
        try:
            d = json.loads(cf.read_text(encoding="utf-8"))
            d["cache_hit"] = True
            return d
        except Exception:
            return None

    lf = _lock_file(sha)
    deadline = time.time() + wait_lock_sec
    while lf.is_file() and time.time() < deadline:
        if cf.is_file():
            try:
                d = json.loads(cf.read_text(encoding="utf-8"))
                d["cache_hit"] = True
                return d
            except Exception:
                return None
        try:
            if time.time() - lf.stat().st_mtime > 30:
                break
        except Exception:
            break
        time.sleep(0.06)

    if cf.is_file():
        try:
            d = json.loads(cf.read_text(encoding="utf-8"))
            d["cache_hit"] = True
            return d
        except Exception:
            return None
    return None


def _get_recognizer():
    global _recognizer
    if _recognizer is not None:
        return _recognizer
    with _recognizer_lock:
        if _recognizer is not None:
            return _recognizer
        import sherpa_onnx

        cfg = load_config()
        model_dir = get_model_dir(cfg)
        model_path = model_dir / "model.int8.onnx"
        tokens_path = model_dir / "tokens.txt"
        if not model_path.is_file() or not tokens_path.is_file():
            raise FileNotFoundError(
                f"SenseVoiceSmall ONNX model not found under {model_dir}. Run `python install.py` first."
            )
        _recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(model_path),
            tokens=str(tokens_path),
            num_threads=int(cfg.get("asr_threads", 4)),
            use_itn=True,
            language=str(cfg.get("asr_language", "auto")),
            debug=False,
        )
        return _recognizer


def warmup_recognizer():
    """Preload SenseVoiceSmall ONNX model into memory for zero cold-start pre-ASR."""
    _get_recognizer()


def decode_audio_16k_mono(audio_path: str) -> Tuple[np.ndarray, float]:
    """Decode any audio format to 16kHz float32 mono numpy array via ffmpeg -> temp wav."""
    cfg = load_config()
    ff = find_ffmpeg(cfg)
    fd, tmp_wav = tempfile.mkstemp(prefix="agy_asr_", suffix=".wav")
    os.close(fd)
    try:
        cmd = [
            ff, "-y", "-nostdin", "-v", "error",
            "-i", str(audio_path),
            "-ac", "1",
            "-ar", "16000",
            "-sample_fmt", "s16",
            tmp_wav,
        ]
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=0x08000000 if os.name == "nt" else 0,
            timeout=30,
        )
        if proc.returncode != 0 or not os.path.isfile(tmp_wav):
            err = proc.stderr.decode("utf-8", errors="ignore").strip()
            raise RuntimeError(f"ffmpeg decode failed: {err[:200]}")
        with wave.open(tmp_wav, "rb") as wf:
            raw = wf.readframes(wf.getnframes())
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        duration = len(samples) / 16000.0
        return samples, duration
    finally:
        try:
            os.unlink(tmp_wav)
        except Exception:
            pass


def split_long_audio(samples: np.ndarray, sr: int = 16000, max_sec: float = 28.0, min_sec: float = 18.0):
    """Split audio >28s at lowest-energy silence valleys so SenseVoice never truncates."""
    n = len(samples)
    max_len = int(max_sec * sr)
    min_len = int(min_sec * sr)
    if n <= max_len:
        return [samples]

    chunks = []
    start = 0
    win = int(0.25 * sr)
    hop = int(0.05 * sr)
    while start < n:
        if n - start <= max_len:
            chunks.append(samples[start:n])
            break
        search_lo = start + min_len
        search_hi = min(n - win, start + max_len)
        best_pos = search_hi
        best_rms = float("inf")
        pos = search_lo
        while pos <= search_hi:
            seg = samples[pos:pos + win]
            rms = float(np.sqrt(np.mean(seg * seg)))
            if rms < best_rms:
                best_rms = rms
                best_pos = pos + win // 2
            pos += hop
        chunks.append(samples[start:best_pos])
        start = best_pos
    return chunks


def _clean_text(text: str) -> str:
    text = re.sub(r"<\|[^|>]+\|>", "", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _prune_cache(max_files: int = 300):
    try:
        files = sorted(get_cache_dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[max_files:]:
            old.unlink(missing_ok=True)
    except Exception:
        pass


def transcribe_file(audio_path: str, use_cache: bool = True, write_sidecar_txt: Optional[bool] = None) -> Dict:
    """Transcribe an audio file offline with SenseVoiceSmall and cache by SHA256."""
    cfg = load_config()
    if write_sidecar_txt is None:
        write_sidecar_txt = bool(cfg.get("write_sidecar_txt", True))

    audio_path = str(audio_path)
    sha = file_sha256(audio_path)
    cf = _cache_file(sha)
    if use_cache:
        cached = read_cache_only(audio_path, wait_lock_sec=8.0)
        if cached is not None:
            return cached

    lf = _lock_file(sha)
    try:
        lf.write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass

    t0 = time.perf_counter()
    try:
        samples, duration = decode_audio_16k_mono(audio_path)
        rec = _get_recognizer()
        chunks = split_long_audio(samples)

        texts = []
        emotions = []
        for chunk in chunks:
            if len(chunk) < 1600:
                continue
            s = rec.create_stream()
            s.accept_waveform(16000, chunk.tolist())
            rec.decode_stream(s)
            res = s.result
            txt = _clean_text(getattr(res, "text", ""))
            if txt:
                texts.append(txt)
            emo = (getattr(res, "emotion", "") or "").strip().strip("<|>").upper()
            if emo:
                emotions.append(emo)

        full_text = "".join(texts) if all(
            not (t and t[0].isascii() and t[0].isalnum()) for t in texts[1:]
        ) else " ".join(texts)
        full_text = full_text.strip()

        emo_raw = ""
        non_neutral = [e for e in emotions if e and e != "NEUTRAL"]
        if non_neutral:
            emo_raw = max(set(non_neutral), key=non_neutral.count)
        elif emotions:
            emo_raw = emotions[0]
        emo_label = EMOTION_MAP.get(emo_raw, emo_raw) if emo_raw else ""

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        result = {
            "sha256": sha,
            "text": full_text,
            "emotion_raw": emo_raw,
            "emotion": emo_label,
            "duration": round(duration, 2),
            "chunks": len(chunks),
            "elapsed_ms": elapsed_ms,
            "cache_hit": False,
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

        tmp = cf.with_suffix(".tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, cf)
        _prune_cache()

        if write_sidecar_txt and full_text:
            try:
                archive_root = get_archive_root(cfg).resolve()
                ap = Path(audio_path).resolve()
                if str(ap).lower().startswith(str(archive_root).lower()):
                    txt_path = ap.with_suffix(".txt")
                    meta = f"{result['ts']} | {result['duration']}s"
                    if emo_label:
                        meta += f" | local_emo:{emo_label}"
                    txt_path.write_text(f"[{meta}]\n{full_text}\n", encoding="utf-8")
            except Exception:
                pass

        return result
    finally:
        try:
            lf.unlink(missing_ok=True)
        except Exception:
            pass


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python src/voice_asr.py <audio_path>")
        sys.exit(1)
    print(json.dumps(transcribe_file(sys.argv[1], use_cache=False), ensure_ascii=False, indent=2))
