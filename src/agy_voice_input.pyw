#!/usr/bin/env python3
"""
Antigravity Native Voice (Windows Push-to-Talk Companion).
- Hold configurable hotkey (default F8) to record from default microphone; press ESC to cancel.
- Release -> encodes mono AAC (.m4a) via ffmpeg into configured archive directory.
- Copies .m4a to Windows clipboard (CF_HDROP) and auto-pastes (Ctrl+V, NEVER Enter!)
  ONLY when a whitelisted target app (default: antigravity.exe) is foreground.
- Background warm-loaded local SenseVoiceSmall pre-transcribes audio to SHA256 cache
  so Antigravity's PreInvocation hook injects the verbatim archive in <10ms.
- Native Win32 Layered Window (UpdateLayeredWindow) 2x anti-aliased glass pill HUD (zero tkinter).
"""
import ctypes
from ctypes import wintypes
import datetime
import math
import os
import queue
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import numpy as np
import sounddevice as sd
from PIL import Image, ImageDraw, ImageFont
import pystray

from config_loader import (
    REPO_ROOT,
    find_ffmpeg,
    get_archive_root,
    get_hotkey_vk,
    get_runtime_dir,
    get_target_processes,
    get_toggle_hotkey_vk,
    load_config,
)

CFG = load_config()
ARCHIVE_ROOT = get_archive_root(CFG)
LOG_PATH = get_runtime_dir() / "voice_input.log"
HOTKEY_NAME = str(CFG.get("hotkey", "F8")).upper()
TOGGLE_HOTKEY_NAME = str(CFG.get("toggle_hotkey", "F9") or "").upper()
VK_HOTKEY = get_hotkey_vk(CFG)
VK_TOGGLE = get_toggle_hotkey_vk(CFG)
VK_ESCAPE = 0x1B
VK_CONTROL = 0x11
VK_V = 0x56
MIN_RECORD_SECONDS = float(CFG.get("min_record_seconds", 0.45))
AUDIO_BITRATE = str(CFG.get("audio_bitrate", "64k"))
TARGET_PROCESS_NAMES = get_target_processes(CFG)
ASR_ENABLED = bool(CFG.get("asr_enabled", True))


def log(msg: str):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


# ======================== Win32 Definitions ========================
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HICON),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
    wintypes.HDC, ctypes.POINTER(POINT), wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
]
user32.UpdateLayeredWindow.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetAsyncKeyState.argtypes = [wintypes.INT]
user32.GetAsyncKeyState.restype = wintypes.SHORT
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.restype = wintypes.BOOL
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.CloseClipboard.restype = wintypes.BOOL
user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.PeekMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]

kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = wintypes.LPVOID
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

CF_HDROP = 15
GMEM_MOVEABLE = 0x0002
GMEM_ZEROINIT = 0x0040
WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TRANSPARENT = 0x00000020
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
KEYEVENTF_KEYUP = 0x0002
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PM_REMOVE = 0x0001


def is_key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def get_foreground_process_name() -> str:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ""
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not hproc:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(hproc)
    return ""


def set_clipboard_file(file_path: str) -> bool:
    """Put a single file path into Windows clipboard as CF_HDROP (Explorer file copy format)."""
    abs_path = os.path.abspath(file_path)
    header = struct.pack("<IiiII", 20, 0, 0, 0, 1)
    payload = header + (abs_path + "\0\0").encode("utf-16le")

    for _ in range(8):
        if user32.OpenClipboard(None):
            try:
                user32.EmptyClipboard()
                hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, len(payload))
                if not hmem:
                    return False
                ptr = kernel32.GlobalLock(hmem)
                if not ptr:
                    kernel32.GlobalFree(hmem)
                    return False
                ctypes.memmove(ptr, payload, len(payload))
                kernel32.GlobalUnlock(hmem)
                if not user32.SetClipboardData(CF_HDROP, hmem):
                    kernel32.GlobalFree(hmem)
                    return False
                return True
            finally:
                user32.CloseClipboard()
        time.sleep(0.04)
    return False


def send_ctrl_v():
    """Safely send Ctrl+V (NEVER Enter) to paste the .m4a file as a previewable attachment."""
    time.sleep(0.06)
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    time.sleep(0.02)
    user32.keybd_event(VK_V, 0, 0, 0)
    time.sleep(0.02)
    user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
    time.sleep(0.02)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


# ======================== Audio Recorder ========================
class VoiceRecorder:
    def __init__(self):
        self.ffmpeg = find_ffmpeg(CFG)
        self.stream = None
        self.chunks = []
        self.samplerate = 48000
        self.level = 0.0
        self.peak_seen = 0.0
        self.started_at = 0.0
        self._lock = threading.Lock()

    def _callback(self, indata, frames, time_info, status):
        with self._lock:
            self.chunks.append(indata.copy())
        rms = float(np.sqrt(np.mean(indata.astype(np.float32) ** 2))) / 32768.0
        self.level = min(1.0, math.sqrt(max(0.0, rms * 14.0)))
        if rms > self.peak_seen:
            self.peak_seen = rms

    def start(self):
        with self._lock:
            self.chunks = []
        self.level = 0.0
        self.peak_seen = 0.0
        self.started_at = time.time()
        try:
            dev = sd.query_devices(kind="input")
            sr = int(dev.get("default_samplerate", 48000))
        except Exception:
            sr = 48000
        self.samplerate = sr
        self.stream = sd.InputStream(
            samplerate=self.samplerate,
            channels=1,
            dtype="int16",
            blocksize=1024,
            callback=self._callback,
        )
        self.stream.start()
        log(f"Recording started @ {self.samplerate}Hz")

    def stop_and_encode(self, cancel: bool = False):
        duration = time.time() - self.started_at if self.started_at else 0.0
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception as e:
                log(f"Stream close err: {e}")
            self.stream = None

        with self._lock:
            chunks = self.chunks
            self.chunks = []

        if cancel or duration < MIN_RECORD_SECONDS or not chunks:
            log(f"Recording discarded (cancel={cancel}, dur={duration:.2f}s)")
            return None, duration, 0

        pcm = np.concatenate(chunks, axis=0).tobytes()
        now = datetime.datetime.now()
        out_dir = ARCHIVE_ROOT / now.strftime("%Y-%m")
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"agy_voice_{now.strftime('%Y%m%d_%H%M%S')}.m4a"

        cmd = [
            self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "s16le", "-ar", str(self.samplerate), "-ac", "1", "-i", "pipe:0",
            "-c:a", "aac", "-b:a", AUDIO_BITRATE, "-movflags", "+faststart",
            str(out_path),
        ]
        proc = subprocess.run(cmd, input=pcm, capture_output=True, creationflags=0x08000000)
        if proc.returncode != 0 or not out_path.exists():
            err = proc.stderr.decode(errors="replace")
            log(f"ffmpeg encode failed rc={proc.returncode}: {err}")
            raise RuntimeError(f"ffmpeg failed: {err}")

        sz = out_path.stat().st_size
        log(f"Encoded {out_path} ({duration:.2f}s, {sz} bytes, peak={self.peak_seen:.4f})")
        return str(out_path), duration, sz


# ======================== Native Win32 Layered Glass Pill HUD ========================
class LayeredPillHUD:
    def __init__(self):
        self.w = 376
        self.h = 62
        self.hwnd = None
        self.bar_hist = [0.10] * 12
        self.visible = False
        self.hide_at = 0.0
        self.cmd_queue = queue.Queue()
        self._wndproc = WNDPROC(self._proc)

        self.font_title = self._load_font(
            [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\msyh.ttc"], 15
        )
        self.font_sub = self._load_font(
            [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\simhei.ttf"], 12
        )

    @staticmethod
    def _load_font(paths, size):
        for p in paths:
            if os.path.isfile(p):
                try:
                    return ImageFont.truetype(p, size)
                except Exception:
                    pass
        return ImageFont.load_default()

    def _proc(self, hwnd, msg, wparam, lparam):
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def create_window(self):
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = "AGYNativeVoiceHUD_v1"
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassExW(ctypes.byref(wc))

        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        x = (sw - self.w) // 2
        y = sh - 160
        self.pos = POINT(x, y)
        ex_style = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT
        self.hwnd = user32.CreateWindowExW(
            ex_style, cls_name, "", WS_POPUP,
            x, y, self.w, self.h, None, None, hinst, None,
        )

    def _push_rgba(self, img: Image.Image):
        if not self.hwnd:
            return
        arr = np.array(img, dtype=np.uint8)
        alpha = arr[:, :, 3:4].astype(np.uint16)
        r = ((arr[:, :, 0:1].astype(np.uint16) * alpha) // 255).astype(np.uint8)
        g = ((arr[:, :, 1:2].astype(np.uint16) * alpha) // 255).astype(np.uint8)
        b = ((arr[:, :, 2:3].astype(np.uint16) * alpha) // 255).astype(np.uint8)
        bgra = np.concatenate([b, g, r, arr[:, :, 3:4]], axis=2).tobytes()

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self.w
        bmi.bmiHeader.biHeight = -self.h
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0

        hdc_screen = user32.GetDC(None)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        bits_ptr = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(hdc_mem, ctypes.byref(bmi), 0, ctypes.byref(bits_ptr), None, 0)
        old_bmp = gdi32.SelectObject(hdc_mem, hbmp)
        ctypes.memmove(bits_ptr, bgra, len(bgra))

        size = SIZE(self.w, self.h)
        src_pt = POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(
            self.hwnd, hdc_screen, ctypes.byref(self.pos), ctypes.byref(size),
            hdc_mem, ctypes.byref(src_pt), 0, ctypes.byref(blend), ULW_ALPHA,
        )
        if not self.visible:
            user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
            self.visible = True

        gdi32.SelectObject(hdc_mem, old_bmp)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)

    def _draw_pill(self, dot_rgba, title, subtitle, bars=None, sub_rgba=(158, 168, 190, 255)):
        s = 2
        im = Image.new("RGBA", (self.w * s, self.h * s), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle(
            [2 * s, 2 * s, (self.w - 3) * s, (self.h - 3) * s],
            radius=28 * s,
            fill=(18, 21, 28, 236),
            outline=(72, 82, 108, 210),
            width=2,
        )
        d.ellipse([18 * s, 24 * s, 30 * s, 36 * s], fill=dot_rgba)
        if bars is not None:
            bx = 250
            for i, val in enumerate(bars):
                bh = max(4, int(val * 30))
                x0 = (bx + i * 9) * s
                y0 = (31 - bh // 2) * s
                y1 = (31 + bh // 2) * s
                col = (255, 107, 122, 255) if val > 0.72 else ((88, 166, 255, 255) if val > 0.22 else (76, 86, 110, 230))
                d.rounded_rectangle([x0, y0, x0 + 5 * s, y1], radius=3 * s, fill=col)

        im_1x = im.resize((self.w, self.h), Image.LANCZOS)
        d1 = ImageDraw.Draw(im_1x)
        d1.text((40, 11), title, font=self.font_title, fill=(242, 245, 250, 255))
        d1.text((40, 34), subtitle, font=self.font_sub, fill=sub_rgba)
        self._push_rgba(im_1x)

    def post(self, kind, *args):
        self.cmd_queue.put((kind, args))

    def pump_once(self):
        msg = wintypes.MSG()
        while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        latest = None
        while True:
            try:
                latest = self.cmd_queue.get_nowait()
            except queue.Empty:
                break

        if latest is not None:
            kind, args = latest
            if kind == "rec":
                elapsed, level, low_warn, mode = args
                self.hide_at = 0.0
                mins, secs = divmod(int(elapsed), 60)
                self.bar_hist = self.bar_hist[1:] + [max(0.10, min(1.0, level))]
                dot = (245, 166, 35, 255) if low_warn else (255, 77, 90, 255)
                if low_warn:
                    sub = "Low mic input detected"
                elif mode == "toggle":
                    sub = f"Press {TOGGLE_HOTKEY_NAME} again to paste · ESC cancel"
                else:
                    sub = f"Release {HOTKEY_NAME} to paste · ESC cancel"
                sub_col = (245, 166, 35, 255) if low_warn else (152, 162, 184, 255)
                title = f"Hands-Free {mins:02d}:{secs:02d}" if mode == "toggle" else f"Recording {mins:02d}:{secs:02d}"
                self._draw_pill(dot, title, sub, bars=self.bar_hist, sub_rgba=sub_col)
            elif kind == "status":
                title, sub, dot, ms = args
                self._draw_pill(dot, title, sub, bars=None)
                self.hide_at = (time.time() + ms / 1000.0) if ms > 0 else 0.0
            elif kind == "hide":
                self.hide_at = 0.0
                if self.hwnd and self.visible:
                    user32.ShowWindow(self.hwnd, SW_HIDE)
                    self.visible = False

        if self.visible and self.hide_at > 0 and time.time() >= self.hide_at:
            self.hide_at = 0.0
            user32.ShowWindow(self.hwnd, SW_HIDE)
            self.visible = False


# ======================== Main Controller & Tray ========================
class AGYVoiceApp:
    def __init__(self):
        self.hud = LayeredPillHUD()
        self.recorder = VoiceRecorder()
        self.running = True
        self.last_file = None
        self.tray = None

    def _finish_recording(self):
        self.hud.post("status", "Encoding .m4a ...", "Please wait", (88, 166, 255, 255), 0)
        try:
            out_path, dur, sz = self.recorder.stop_and_encode(cancel=False)
            if not out_path:
                self.hud.post("hide")
            else:
                self.last_file = out_path
                ok = set_clipboard_file(out_path)
                kb = max(1, sz // 1024)
                fg = get_foreground_process_name()
                if ok and fg in TARGET_PROCESS_NAMES:
                    send_ctrl_v()
                    self.hud.post(
                        "status",
                        f"Pasted audio ({dur:.1f}s · {kb}KB)",
                        "Preview in input box, press Enter to send",
                        (63, 185, 80, 255),
                        1600,
                    )
                elif ok:
                    self.hud.post(
                        "status",
                        f"Copied audio ({dur:.1f}s · {kb}KB)",
                        f"Active app ({fg or 'unknown'}) not whitelisted",
                        (245, 166, 35, 255),
                        2200,
                    )
                else:
                    self.hud.post("status", "Clipboard write failed", "Saved to archive folder", (255, 77, 90, 255), 2200)
                if ASR_ENABLED:
                    threading.Thread(target=self._pre_transcribe, args=(out_path,), daemon=True).start()
        except Exception as e:
            log(f"Encode/paste error: {e}")
            self.hud.post("status", "Encode failed", str(e)[:34], (255, 77, 90, 255), 2500)

    def _hotkey_loop(self):
        rec_mode = None  # None | "hold" | "toggle"
        cancelled_hold = False
        toggle_prev = False
        last_toggle_ts = 0.0
        while self.running:
            now = time.time()
            key_down = is_key_down(VK_HOTKEY)
            toggle_down = bool(VK_TOGGLE) and is_key_down(VK_TOGGLE)
            toggle_pressed = toggle_down and not toggle_prev and (now - last_toggle_ts > 0.25)
            toggle_prev = toggle_down

            if rec_mode is None:
                if key_down and not cancelled_hold:
                    try:
                        self.recorder.start()
                        rec_mode = "hold"
                    except Exception as e:
                        log(f"Start rec failed: {e}")
                        self.hud.post("status", "Mic open failed", str(e)[:34], (255, 77, 90, 255), 2500)
                        cancelled_hold = True
                elif toggle_pressed:
                    last_toggle_ts = now
                    try:
                        self.recorder.start()
                        rec_mode = "toggle"
                    except Exception as e:
                        log(f"Start toggle rec failed: {e}")
                        self.hud.post("status", "Mic open failed", str(e)[:34], (255, 77, 90, 255), 2500)
                elif not key_down and cancelled_hold:
                    cancelled_hold = False
            else:
                elapsed = now - self.recorder.started_at
                if is_key_down(VK_ESCAPE):
                    self.recorder.stop_and_encode(cancel=True)
                    if rec_mode == "hold":
                        cancelled_hold = True
                    rec_mode = None
                    self.hud.post("status", "Recording cancelled", "Discarded without touching clipboard", (140, 148, 168, 255), 1100)
                elif rec_mode == "hold" and not key_down:
                    rec_mode = None
                    self._finish_recording()
                elif rec_mode == "toggle" and toggle_pressed:
                    last_toggle_ts = now
                    rec_mode = None
                    self._finish_recording()
                else:
                    low_warn = (elapsed > 1.2 and self.recorder.peak_seen < 0.002)
                    self.hud.post("rec", elapsed, self.recorder.level, low_warn, rec_mode)
            time.sleep(0.025)

    def _make_tray_icon(self):
        im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.ellipse([4, 4, 60, 60], fill=(24, 28, 42, 255), outline=(88, 166, 255, 255), width=4)
        d.rounded_rectangle([24, 14, 40, 38], radius=8, fill=(240, 244, 252, 255))
        d.arc([18, 22, 46, 46], start=0, end=180, fill=(88, 166, 255, 255), width=3)
        d.line([32, 46, 32, 53], fill=(88, 166, 255, 255), width=3)
        d.line([24, 53, 40, 53], fill=(88, 166, 255, 255), width=3)
        return im

    def _startup_lnk_path(self) -> Path:
        return Path(os.environ["APPDATA"]) / r"Microsoft\Windows\Start Menu\Programs\Startup\AntigravityNativeVoice.lnk"

    def _toggle_startup(self, icon, item):
        lnk = self._startup_lnk_path()
        if lnk.exists():
            lnk.unlink(missing_ok=True)
            log("Removed startup shortcut")
        else:
            vbs = str(REPO_ROOT / "scripts" / "start_silent.vbs")
            wd = str(REPO_ROOT)
            ps = (
                f'$ws=New-Object -ComObject WScript.Shell;'
                f'$s=$ws.CreateShortcut("{lnk}");'
                f'$s.TargetPath="wscript.exe";'
                f'$s.Arguments="""{vbs}""";'
                f'$s.WorkingDirectory="{wd}";'
                f'$s.Save()'
            )
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000)
            log("Added startup shortcut")

    def _re_copy_last(self, icon, item):
        if self.last_file and os.path.isfile(self.last_file):
            set_clipboard_file(self.last_file)
            self.hud.post("status", "Re-copied last audio", os.path.basename(self.last_file), (63, 185, 80, 255), 1400)

    def _open_archive(self, icon, item):
        ARCHIVE_ROOT.mkdir(parents=True, exist_ok=True)
        os.startfile(str(ARCHIVE_ROOT))

    def _quit(self, icon, item):
        self.running = False
        if self.tray:
            self.tray.stop()

    def _start_tray(self):
        hint = f"Hold {HOTKEY_NAME} / Tap {TOGGLE_HOTKEY_NAME}" if VK_TOGGLE else f"Hold {HOTKEY_NAME}"
        menu = pystray.Menu(
            pystray.MenuItem(f"Antigravity Native Voice ({hint})", None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Open Voice Archive", self._open_archive),
            pystray.MenuItem("Re-copy Last Voice Clip", self._re_copy_last),
            pystray.MenuItem("Run on Windows Startup", self._toggle_startup, checked=lambda item: self._startup_lnk_path().exists()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._quit),
        )
        self.tray = pystray.Icon("AntigravityNativeVoice", self._make_tray_icon(), f"Antigravity Native Voice ({hint})", menu)
        self.tray.run()

    def _warmup_asr(self):
        if not ASR_ENABLED:
            return
        try:
            import voice_asr
            voice_asr.warmup_recognizer()
            log("SenseVoiceSmall ASR warmed up in background")
        except Exception as e:
            log(f"ASR warmup skipped: {e}")

    def _pre_transcribe(self, audio_path: str):
        try:
            import voice_asr
            res = voice_asr.transcribe_file(audio_path, use_cache=True)
            log(
                f"Pre-ASR done: {os.path.basename(audio_path)} "
                f"({res.get('duration')}s -> {res.get('elapsed_ms')}ms, emo={res.get('emotion')}, len={len(res.get('text',''))})"
            )
        except Exception as e:
            log(f"Pre-ASR error: {e}")

    def run(self):
        hint = f"Hold {HOTKEY_NAME} · Tap {TOGGLE_HOTKEY_NAME} hands-free" if VK_TOGGLE else f"Hold {HOTKEY_NAME} to talk"
        log(f"=== Antigravity Native Voice started ({hint}) ===")
        self.hud.create_window()
        threading.Thread(target=self._hotkey_loop, daemon=True).start()
        threading.Thread(target=self._start_tray, daemon=True).start()
        threading.Thread(target=self._warmup_asr, daemon=True).start()
        self.hud.post("status", "Antigravity Native Voice Ready", hint, (88, 166, 255, 255), 2400)
        while self.running:
            self.hud.pump_once()
            time.sleep(0.025)


def ensure_single_instance():
    mutex = kernel32.CreateMutexW(None, False, "Global\\AntigravityNativeVoice_SingleInstance_v1")
    if kernel32.GetLastError() == 183:
        sys.exit(0)
    return mutex


if __name__ == "__main__":
    import traceback

    def _excepthook(t, v, tb):
        log("UNCAUGHT: " + "".join(traceback.format_exception(t, v, tb)))

    sys.excepthook = _excepthook
    _m = ensure_single_instance()
    AGYVoiceApp().run()
