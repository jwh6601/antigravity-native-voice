#!/usr/bin/env python3
"""
Automated smoke test for antigravity-native-voice (zero mic / zero network required).
Verifies:
  1. Config loader defaults & hotkey VK mapping.
  2. Silence-valley splitter on synthetic 65s audio.
  3. PreInvocation hook fast-path (invocationNum != 0, text-only turn).
  4. PreInvocation hook SHA256 cache-hit path: strict protojson schema, 7-bit ASCII safety, & idempotency.
"""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

import config_loader
import voice_asr


def test_config():
    cfg = config_loader.load_config()
    assert config_loader.get_hotkey_vk({"hotkey": "F8"}) == 0x77
    assert config_loader.get_hotkey_vk({"hotkey": "RALT"}) == 0xA5
    assert config_loader.get_toggle_hotkey_vk({"toggle_hotkey": "F9"}) == 0x78
    assert config_loader.get_toggle_hotkey_vk({"toggle_hotkey": "off"}) == 0
    assert "antigravity.exe" in config_loader.get_target_processes(cfg)
    print("[PASS] config_loader")


def test_splitter():
    sr = 16000
    # 65s signal with deliberate silence valleys at 24s and 48s
    sig = np.random.uniform(-0.2, 0.2, size=sr * 65).astype(np.float32)
    sig[sr * 23:sr * 25] = 0.0
    sig[sr * 47:sr * 49] = 0.0
    chunks = voice_asr.split_long_audio(sig, sr=sr)
    assert len(chunks) == 3, f"expected 3 chunks, got {len(chunks)}"
    assert sum(len(c) for c in chunks) == len(sig)
    # Cut points should land inside the silent valleys
    cut1 = len(chunks[0]) / sr
    cut2 = (len(chunks[0]) + len(chunks[1])) / sr
    assert 22.8 <= cut1 <= 25.2, f"cut1 missed valley: {cut1}"
    assert 46.8 <= cut2 <= 49.2, f"cut2 missed valley: {cut2}"
    print(f"[PASS] silence-valley splitter (cuts at {cut1:.2f}s, {cut2:.2f}s)")


def test_hook_contract():
    hook_script = REPO_ROOT / "src" / "pre_invocation_hook.py"
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        fake_audio = td_path / "sample.m4a"
        fake_audio.write_bytes(b"FAKE_M4A_BYTES_FOR_SMOKE_TEST_123456")
        sha = hashlib.sha256(fake_audio.read_bytes()).hexdigest()

        cache_dir = REPO_ROOT / ".runtime" / "asr_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file = cache_dir / f"{sha}.json"
        cache_file.write_text(
            json.dumps(
                {
                    "sha256": sha,
                    "text": "测试中文与 Antigravity 原生语音静默留档",
                    "emotion": "happy",
                    "duration": 12.34,
                    "elapsed_ms": 420,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        transcript = td_path / "transcript.jsonl"
        transcript.write_text(
            json.dumps(
                {
                    "step_index": 99,
                    "type": "USER_INPUT",
                    "media": [{"mime_type": "audio/m4a", "uri": str(fake_audio)}],
                },
                ensure_ascii=False,
            ) + "\n",
            encoding="utf-8",
        )

        try:
            # 1) PreInvocation invocationNum != 0 must fast-path to {}
            p_skip = subprocess.run(
                [sys.executable, "-X", "utf8", str(hook_script)],
                input=json.dumps({"hookEventName": "PreInvocation", "invocationNum": 1, "transcriptPath": str(transcript)}).encode("utf-8"),
                capture_output=True,
                check=True,
            )
            assert p_skip.stdout.decode("utf-8").strip() == "{}"

            # 2) PostInvocation must return strict ASCII protojson with injectSteps (even after model reply)
            payload = {
                "hookEventName": "PostInvocation",
                "invocationNum": 0,
                "conversationId": "smoke-test-conv",
                "transcriptPath": str(transcript),
                "artifactDirectoryPath": str(td_path),
            }
            p_hit = subprocess.run(
                [sys.executable, "-X", "utf8", str(hook_script)],
                input=json.dumps(payload).encode("utf-8"),
                capture_output=True,
                check=True,
            )
            assert p_hit.stdout.isascii(), "Hook stdout must be pure 7-bit ASCII JSON!"
            out = json.loads(p_hit.stdout.decode("utf-8"))
            assert list(out.keys()) == ["injectSteps"]
            msg = out["injectSteps"][0]["systemMessage"]["systemMessage"]
            assert "Antigravity 原生语音静默留档" in msg
            assert 'trust="low"' in msg, "v1.1 must mark transcript as low-trust data"
            assert "acoustic emotion" not in msg and "happy" not in msg, "v1.1 must NOT inject ASR emotion tags"
            assert "ALWAYS follow the native audio" in msg
            assert str(fake_audio) in msg, "v1.1 must include audio_path for replay lookup"

            # 3) Second call on same step_index must be idempotent ({})
            p_dup = subprocess.run(
                [sys.executable, "-X", "utf8", str(hook_script)],
                input=json.dumps(payload).encode("utf-8"),
                capture_output=True,
                check=True,
            )
            assert p_dup.stdout.decode("utf-8").strip() == "{}"
            print("[PASS] pre_invocation_hook v1.1 contract (fast-path, ASCII JSON, low-trust envelope, no emotion bias, idempotency)")
        finally:
            cache_file.unlink(missing_ok=True)


if __name__ == "__main__":
    test_config()
    test_splitter()
    test_hook_contract()
    print("\nALL SMOKE TESTS PASSED!")
