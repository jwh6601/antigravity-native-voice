#!/usr/bin/env python3
"""
Antigravity Global PreInvocation Hook: Silent Voice Transcript Archiver.

- Fast-path (<10ms): exits immediately with `{}` when invocationNum != 0 or turn has no audio.
- Zero-import cache hit (~7ms): checks SHA256 cache written by background pre-ASR using stdlib only.
- Offline fallback: if user dragged/uploaded an uncached audio file, runs local SenseVoiceSmall ASR.
- Injects verbatim transcript as a collapsible persistent `systemMessage` via strict protojson
  (7-bit ASCII escaped so Windows CP936 stdout pipes never corrupt UTF-8).
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
REPO_ROOT = SRC_DIR.parent
RUNTIME_DIR = REPO_ROOT / ".runtime"
CACHE_DIR = RUNTIME_DIR / "asr_cache"
HOOK_LOG = RUNTIME_DIR / "hook.log"
AUDIO_EXTS = {".m4a", ".mp3", ".wav", ".aac", ".ogg", ".flac", ".opus", ".webm"}


def log(msg: str):
    try:
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(HOOK_LOG, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def fast_read_cache(audio_path: str, wait_lock_sec: float = 8.0):
    """Pure-stdlib SHA256 cache reader (avoids importing numpy/sherpa_onnx on cache hit)."""
    if not os.path.isfile(audio_path):
        return None
    sha = sha256_file(audio_path)
    cf = CACHE_DIR / f"{sha}.json"
    if cf.is_file():
        try:
            d = json.loads(cf.read_text(encoding="utf-8"))
            d["cache_hit"] = True
            return d
        except Exception:
            return None

    lf = CACHE_DIR / f"{sha}.lock"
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


def find_latest_user_audio_step(transcript_path: str):
    """Scan tail of transcript.jsonl to locate latest USER_INPUT step with audio attachments."""
    if not transcript_path or not os.path.isfile(transcript_path):
        return None, []
    try:
        size = os.path.getsize(transcript_path)
        read_bytes = min(size, 262144)
        with open(transcript_path, "rb") as f:
            if size > read_bytes:
                f.seek(size - read_bytes)
            raw = f.read().decode("utf-8", errors="ignore")
        for line in reversed(raw.splitlines()):
            line = line.strip()
            if not line or '"USER_INPUT"' not in line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if obj.get("type") != "USER_INPUT":
                continue
            step_idx = obj.get("step_index")
            audio_paths = []
            for m in obj.get("media") or []:
                mime = (m.get("mime_type") or "").lower()
                uri = m.get("uri") or ""
                if uri.startswith("file:///"):
                    uri = uri[8:]
                ext = os.path.splitext(uri)[1].lower()
                if (mime.startswith("audio/") or ext in AUDIO_EXTS) and uri and os.path.isfile(uri):
                    audio_paths.append(uri)
            return step_idx, audio_paths
    except Exception as e:
        log(f"transcript parse error: {e}")
    return None, []


def load_state(state_path: Path) -> dict:
    try:
        if state_path.is_file():
            return json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def save_state(state_path: Path, data: dict):
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        if len(data) > 100:
            keys = sorted(data.keys())[-80:]
            data = {k: data[k] for k in keys}
        state_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def main():
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="ignore")
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    t0 = time.perf_counter()
    try:
        raw_in = sys.stdin.read()
        payload = json.loads(raw_in) if raw_in.strip() else {}
    except Exception as e:
        log(f"stdin parse error: {e}")
        sys.stdout.write("{}")
        return

    if payload.get("invocationNum", 0) != 0:
        sys.stdout.write("{}")
        return

    transcript_path = payload.get("transcriptPath") or ""
    conv_id = payload.get("conversationId") or "unknown"
    artifact_dir = payload.get("artifactDirectoryPath") or ""

    step_idx, audio_paths = find_latest_user_audio_step(transcript_path)
    if not audio_paths:
        sys.stdout.write("{}")
        return

    state_path = (
        Path(artifact_dir) / "scratch" / ".voice_hook_state.json"
        if artifact_dir
        else CACHE_DIR / ".hook_state.json"
    )
    state_key = f"{conv_id}:{step_idx}"
    state = load_state(state_path)
    if state_key in state:
        sys.stdout.write("{}")
        return

    entries = []
    for ap in audio_paths:
        res = fast_read_cache(ap, wait_lock_sec=8.0)
        if res is None:
            try:
                if str(SRC_DIR) not in sys.path:
                    sys.path.insert(0, str(SRC_DIR))
                import voice_asr
                res = voice_asr.transcribe_file(ap, use_cache=False, write_sidecar_txt=False)
            except Exception as e:
                log(f"fallback ASR failed for {ap}: {e}")
                continue

        txt = (res.get("text") or "").strip()
        if not txt:
            continue
        dur = res.get("duration", 0)
        emo = res.get("emotion", "neutral")
        hit = "cache" if res.get("cache_hit") else f"live:{res.get('elapsed_ms', 0)}ms"
        entries.append((dur, emo, txt, hit))

    if not entries:
        sys.stdout.write("{}")
        return

    state[state_key] = int(time.time())
    save_state(state_path, state)

    parts = []
    for idx, (dur, emo, txt, _hit) in enumerate(entries, 1):
        prefix = f"Audio #{idx} " if len(entries) > 1 else ""
        parts.append(f"[{prefix}Native Voice Transcript Archive | {dur}s | acoustic emotion: {emo}]\n{txt}")

    body = (
        "\n\n".join(parts)
        + "\n\n(Silent archival note: local offline verbatim transcript for long-term search and /compact persistence. "
          "Rely on the native audio attachment for prosody/tone; do NOT repeat or transcribe the user's speech in your reply.)"
    )

    out = {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": body
                }
            }
        ]
    }
    total_ms = int((time.perf_counter() - t0) * 1000)
    log(f"Injected step={step_idx} files={len(entries)} hits={[e[3] for e in entries]} total={total_ms}ms")
    sys.stdout.write(json.dumps(out, ensure_ascii=True))
    sys.stdout.flush()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"UNCAUGHT: {e}")
        sys.stdout.write("{}")
        sys.stdout.flush()
