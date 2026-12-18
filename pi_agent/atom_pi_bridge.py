#!/usr/bin/env python3
"""
Lightweight Python 3.5 Hardware Bridge for Kodansha ATOM (Raspberry Pi 3).
Zero third-party dependencies — pure Python 3.5 stdlib + ATOM's built-in tools:
- Head Camera:    /dev/video0 via ffmpeg
- Speaker:        HiFiBerry I2S DAC via mpg123 + sox (Little-Boy Robot DSP) + paplay
- Microphone:     USB PnP Audio via arecord
- Telemetry/Stop: /home/share/palro/bin/tools/STM32Tool (-6, -61, -62)
- 18 Servos:      /media/atom/palro/bin/tools/ActuatorTool (persistent PTY session)
- Chest Display:  320x240 X11 DISPLAY=:0
"""

import json
import os
import pty
import re
import select
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, urlparse


HOST = "0.0.0.0"
PORT = int(os.environ.get("ATOM_BRIDGE_PORT", "8081"))

SAPIE_ENV = dict(os.environ)
SAPIE_ENV["SAPIE_HOME"] = "/home/share/palro"
SAPIE_ENV["LD_LIBRARY_PATH"] = (
    "/usr/local/lib:/home/share/palro/lib:/usr/palro/lib:"
    + os.environ.get("LD_LIBRARY_PATH", "")
)

STM32_TOOL = "/home/share/palro/bin/tools/STM32Tool"
ACTUATOR_TOOL = "/media/atom/palro/bin/tools/ActuatorTool"
PA_SINK = "alsa_output.platform-soc_sound.analog-stereo"

UPPER_BODY_IDS = set([2, 3, 4, 5, 6, 7, 8, 9])

# Verified from this unit's decrypted /home/atom/AtomData/etc/common/ServoBasicTable.def
# servo_id -> (min_deg, max_deg)
SERVO_LIMITS = {
    2: (-40.0, 12.0),   # Head Pitch
    3: (-58.0, 58.0),   # Head Yaw
    4: (-160.0, 28.0),  # Right Shoulder Pitch
    5: (-95.0, 12.0),   # Right Shoulder Roll
    6: (-4.0, 95.0),    # Right Elbow
    7: (-160.0, 28.0),  # Left Shoulder Pitch
    8: (-12.0, 95.0),   # Left Shoulder Roll
    9: (-95.0, 4.0),    # Left Elbow
}

_cam_lock = threading.Lock()
_audio_lock = threading.Lock()
_last_frame = None
_last_frame_ts = 0.0
_estop_active = False
_upper_body_only = True


def _run(cmd, timeout=8, input_bytes=None):
    return subprocess.run(
        cmd,
        input=input_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=SAPIE_ENV,
        timeout=timeout,
    )


class ActuatorSession:
    """Persistent PTY wrapper around ATOM's ActuatorTool staying in Control Menu (1)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc = None
        self._master = None
        self._torque_ready = set()
        self._last_angles = {}

    def _read_until(self, marker=None, timeout=1.5):
        buf = bytearray()
        t0 = time.time()
        while time.time() - t0 < timeout:
            r, _, _ = select.select([self._master], [], [], 0.06)
            if r:
                try:
                    chunk = os.read(self._master, 4096)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    if marker and marker in buf:
                        break
                except OSError:
                    break
            elif marker is None and len(buf) > 0:
                break
        return bytes(buf)

    def _ensure_open(self):
        if self._proc is not None and self._proc.poll() is None:
            return
        self.close()
        m, s = pty.openpty()
        self._master = m
        self._proc = subprocess.Popen(
            [ACTUATOR_TOOL],
            stdin=s,
            stdout=s,
            stderr=s,
            env=SAPIE_ENV,
            close_fds=True,
        )
        os.close(s)
        self._read_until(b"99 :", timeout=3.0)
        # Enter Control Menu (1)
        os.write(self._master, b"1\n")
        self._read_until(b"88 :", timeout=1.5)
        self._torque_ready.clear()

    def close(self):
        if self._proc is not None:
            try:
                if self._master is not None:
                    os.write(self._master, b"99\n")
                    time.sleep(0.1)
            except Exception:
                pass
            try:
                self._proc.terminate()
                self._proc.wait(timeout=1.5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        if self._master is not None:
            try:
                os.close(self._master)
            except Exception:
                pass
            self._master = None
        self._torque_ready.clear()

    def set_torque(self, ids, enabled):
        val = 1 if enabled else 0
        with self._lock:
            self._ensure_open()
            for sid in ids:
                if _upper_body_only and sid not in UPPER_BODY_IDS:
                    continue
                os.write(self._master, b"4\n")
                self._read_until(b"=>", timeout=0.6)
                os.write(self._master, "{0} {1}\n".format(int(sid), val).encode("ascii"))
                self._read_until(b"88 :", timeout=0.8)
                if enabled:
                    self._torque_ready.add(int(sid))
                else:
                    self._torque_ready.discard(int(sid))
        return {"ok": True, "enabled": bool(enabled), "ids": list(ids)}

    def move_servos(self, servo_angles, duration_ms=400):
        if _estop_active:
            raise RuntimeError("Emergency Stop is active")
        # ActuatorTool Time is in 10ms ticks (e.g. 50 = 500ms)
        ticks = max(8, min(500, int(round(float(duration_ms) / 10.0))))
        moved = {}
        warnings = []
        with self._lock:
            self._ensure_open()
            for raw_id, raw_deg in servo_angles.items():
                sid = int(raw_id)
                if _upper_body_only and sid not in UPPER_BODY_IDS:
                    warnings.append("Locked lower-body servo {0}".format(sid))
                    continue
                deg = float(raw_deg)
                if sid in SERVO_LIMITS:
                    lo, hi = SERVO_LIMITS[sid]
                    clamped = max(lo, min(hi, deg))
                    if clamped != deg:
                        warnings.append("Clamped ID {0} to {1:.1f}".format(sid, clamped))
                    deg = clamped
                # Auto-enable torque on this upper-body servo if not yet enabled
                if sid not in self._torque_ready:
                    os.write(self._master, b"4\n")
                    self._read_until(b"=>", timeout=0.6)
                    os.write(self._master, "{0} 1\n".format(sid).encode("ascii"))
                    self._read_until(b"88 :", timeout=0.8)
                    self._torque_ready.add(sid)

                os.write(self._master, b"2\n")
                self._read_until(b"=>", timeout=0.6)
                os.write(self._master, "{0} {1:.1f} {2}\n".format(sid, deg, ticks).encode("ascii"))
                self._read_until(b"88 :", timeout=0.8)
                moved[str(sid)] = round(deg, 2)
                self._last_angles[str(sid)] = round(deg, 2)
        return {"ok": True, "moved": moved, "ticks_10ms": ticks, "warnings": warnings}

    def read_angles(self):
        with self._lock:
            self._ensure_open()
            # Back to main menu -> Info (2) -> Angles (2) -> Back -> Control (1)
            os.write(self._master, b"88\n")
            self._read_until(b"99 :", timeout=0.8)
            os.write(self._master, b"2\n")
            self._read_until(b"88 :", timeout=0.8)
            os.write(self._master, b"2\n")
            raw = self._read_until(b"88 :", timeout=1.5).decode("utf-8", "replace")
            os.write(self._master, b"88\n")
            self._read_until(b"99 :", timeout=0.8)
            os.write(self._master, b"1\n")
            self._read_until(b"88 :", timeout=0.8)

            angles = {}
            for m in re.finditer(r"\[(\d+)\]:\s*([+-]?\d+(?:\.\d+)?)", raw):
                sid = str(int(m.group(1)))
                angles[sid] = float(m.group(2))
            if angles:
                self._last_angles.update(angles)
            return angles


_actuator = ActuatorSession()


def get_telemetry():
    info = {
        "online": True,
        "estop_active": _estop_active,
        "upper_body_only": _upper_body_only,
        "video0_exists": os.path.exists("/dev/video0"),
        "ttyama0_exists": os.path.exists("/dev/ttyAMA0"),
    }
    try:
        res = _run([STM32_TOOL, "-6"], timeout=4)
        txt = res.stdout.decode("utf-8", "replace")
        for key, label in [
            ("stm32_mv", "STM32動作電圧"),
            ("charging", "充電状態"),
            ("ac_connected", "AC挿抜状態"),
            ("battery_mv", "バッテリ電圧"),
            ("servo_mv", "サーボ電圧"),
            ("servo_power", "サーボ電源"),
        ]:
            m = re.search(label + r"\s*---\s*(\d+)", txt)
            if m:
                info[key] = int(m.group(1))
    except Exception as exc:
        info["stm32_error"] = str(exc)
    return info


def capture_camera_jpeg():
    global _last_frame, _last_frame_ts
    with _cam_lock:
        now = time.time()
        if _last_frame is not None and (now - _last_frame_ts) < 0.25:
            return _last_frame
        cmd = [
            "/usr/bin/ffmpeg",
            "-loglevel", "error",
            "-f", "v4l2",
            "-video_size", "640x480",
            "-i", "/dev/video0",
            "-vframes", "1",
            "-q:v", "6",
            "-f", "image2pipe",
            "-vcodec", "mjpeg",
            "-",
        ]
        res = _run(cmd, timeout=5)
        if res.returncode == 0 and res.stdout.startswith(b"\xff\xd8"):
            _last_frame = res.stdout
            _last_frame_ts = time.time()
            return _last_frame
        raise RuntimeError(
            "Camera capture failed (rc={0}): {1}".format(
                res.returncode, res.stderr.decode("utf-8", "replace")[:200]
            )
        )


def play_mp3_on_speaker(mp3_bytes, style="boy_robot"):
    with _audio_lock:
        with tempfile.TemporaryDirectory() as td:
            in_mp3 = os.path.join(td, "in.mp3")
            raw_wav = os.path.join(td, "raw.wav")
            out_wav = os.path.join(td, "out.wav")
            with open(in_mp3, "wb") as f:
                f.write(mp3_bytes)

            try:
                _run(["pacmd", "set-sink-volume", PA_SINK, "54000"], timeout=2)
            except Exception:
                pass

            r1 = _run(["/usr/bin/mpg123", "-q", "-w", raw_wav, in_mp3], timeout=12)
            if r1.returncode != 0 or not os.path.exists(raw_wav):
                raise RuntimeError("mpg123 decode failed")

            target_wav = raw_wav
            if style != "boy_natural" and style != "natural":
                if style == "heavy_robot":
                    sox_fx = ["speed", "0.96", "flanger", "0", "3", "0", "80", "0.8", "sine", "35", "lin", "echo", "0.8", "0.85", "14", "0.48", "highpass", "220", "lowpass", "3800"]
                else:
                    sox_fx = ["speed", "1.08", "flanger", "0", "1.8", "0", "70", "0.45", "sine", "22", "lin", "echo", "0.8", "0.88", "9", "0.35", "highpass", "280", "lowpass", "4600"]
                r2 = _run(["/usr/bin/sox", raw_wav, out_wav] + sox_fx, timeout=12)
                if r2.returncode == 0 and os.path.exists(out_wav):
                    target_wav = out_wav

            r3 = _run(["/usr/bin/paplay", "--device=" + PA_SINK, target_wav], timeout=25)
            if r3.returncode != 0:
                _run(["/usr/bin/aplay", "-D", "plughw:1,0", target_wav], timeout=25)
    return True


def record_mic_wav(seconds=4):
    sec = max(1, min(12, int(seconds)))
    with tempfile.TemporaryDirectory() as td:
        out_wav = os.path.join(td, "mic.wav")
        cmd = [
            "/usr/bin/arecord",
            "-D", "plughw:2,0",
            "-f", "S16_LE",
            "-r", "16000",
            "-c", "1",
            "-d", str(sec),
            out_wav,
        ]
        res = _run(cmd, timeout=sec + 5)
        if res.returncode != 0 or not os.path.exists(out_wav):
            raise RuntimeError(
                "arecord failed: " + res.stderr.decode("utf-8", "replace")[:200]
            )
        with open(out_wav, "rb") as f:
            return f.read()


def open_chest_url(url):
    env = dict(SAPIE_ENV)
    env["DISPLAY"] = ":0"
    subprocess.Popen(["pkill", "-f", "firefox"], env=env)
    time.sleep(0.6)
    subprocess.Popen(
        ["/usr/bin/firefox", "--new-window", url],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return {"opened": url, "display": ":0"}


def trigger_estop():
    global _estop_active
    _estop_active = True
    try:
        _actuator.set_torque(list(UPPER_BODY_IDS), False)
    except Exception:
        pass
    _actuator.close()
    _run([STM32_TOOL, "-62"], timeout=4)
    return {"estop_active": True, "servo_power": 0}


def clear_estop():
    global _estop_active
    _estop_active = False
    _run([STM32_TOOL, "-61"], timeout=4)
    return {"estop_active": False, "servo_power": 1}


class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class BridgeHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        return self.rfile.read(length) if length > 0 else b""

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/health", "/telemetry"):
            self._send_json(get_telemetry())
            return

        if parsed.path == "/servo/angles":
            try:
                self._send_json({"angles": _actuator.read_angles()})
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        if parsed.path == "/frame.jpg":
            try:
                jpg = capture_camera_jpeg()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(jpg)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(jpg)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=503)
            return

        self._send_json({"error": "Not found"}, status=404)

    def do_POST(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)

        if parsed.path == "/servo/pose":
            try:
                body = json.loads(self._read_body().decode("utf-8") or "{}")
                servos = body.get("servos") or {}
                duration_ms = int(body.get("duration_ms", 400))
                self._send_json(_actuator.move_servos(servos, duration_ms=duration_ms))
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        if parsed.path == "/servo/torque":
            try:
                body = json.loads(self._read_body().decode("utf-8") or "{}")
                enabled = bool(body.get("enabled", True))
                ids = body.get("ids") or list(UPPER_BODY_IDS)
                self._send_json(_actuator.set_torque(ids, enabled))
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        if parsed.path == "/speak_mp3":
            raw = self._read_body()
            if not raw:
                self._send_json({"error": "Empty MP3"}, status=400)
                return
            style = (qs.get("style") or ["boy_robot"])[0]
            try:
                play_mp3_on_speaker(raw, style=style)
                self._send_json({"ok": True, "bytes": len(raw), "style": style})
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        if parsed.path == "/record":
            sec = int((qs.get("seconds") or ["4"])[0])
            try:
                wav = record_mic_wav(seconds=sec)
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav)))
                self.end_headers()
                self.wfile.write(wav)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        if parsed.path == "/chest/open":
            try:
                body = json.loads(self._read_body().decode("utf-8") or "{}")
                url = str(body.get("url", "")).strip()
                if not url:
                    self._send_json({"error": "Missing url"}, status=400)
                    return
                self._send_json(open_chest_url(url))
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        if parsed.path == "/estop":
            self._send_json(trigger_estop())
            return

        if parsed.path == "/estop/clear":
            self._send_json(clear_estop())
            return

        self._send_json({"error": "Not found"}, status=404)


def main():
    srv = ThreadingHTTPServer((HOST, PORT), BridgeHandler)
    print("ATOM Pi Hardware Bridge listening on http://{0}:{1}".format(HOST, PORT), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
