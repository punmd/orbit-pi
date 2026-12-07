#!/usr/bin/env python3
"""On-demand 3-lens MPEG-TS HTTP bridge sharing one O-KAM P2P demux session."""

from __future__ import annotations

from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import os
import re
import signal
import struct
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, "/opt/okam")
import app_entrypoint as ae  # noqa: E402
from okam_native.bridge import stream_token  # noqa: E402
from okam_native.p2p import open_stream_process  # noqa: E402

DEMUX_HELPER = "/data/three_lens/okam-hybris-demux"
PORT = int(os.environ.get("PORT", "8100"))
CAMERA_ALIAS = os.environ.get("CAMERA_ALIAS", "front_door")
IDLE_TIMEOUT = float(os.environ.get("IDLE_TIMEOUT", "45"))
MAX_LENSES = 3


def _is_idr_frame(payload: bytes) -> bool:
    idx = payload.find(b"\x00\x00\x00\x01")
    while idx != -1 and idx + 4 < len(payload):
        nal_type = payload[idx + 4] & 0x1F
        if nal_type in (5, 7):
            return True
        idx = payload.find(b"\x00\x00\x00\x01", idx + 4)
    return False


class _Subscription:
    def __init__(self, hub: "DemuxHub", lens_id: int, initial_frames: list[bytes]) -> None:
        self._hub = hub
        self._lens_id = lens_id
        self._q: deque[bytes] = deque(initial_frames, maxlen=160)
        self._cv = threading.Condition()
        self._closed = False

    def push(self, data: bytes) -> None:
        with self._cv:
            if self._closed:
                return
            self._q.append(data)
            self._cv.notify_all()

    def close(self) -> None:
        with self._cv:
            if self._closed:
                return
            self._closed = True
            self._cv.notify_all()
        self._hub._unsubscribe(self._lens_id, self)

    def __iter__(self):
        while True:
            with self._cv:
                while not self._q and not self._closed:
                    self._cv.wait(timeout=1.0)
                if self._q:
                    yield self._q.popleft()
                elif self._closed:
                    return


class DemuxHub:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subs: dict[int, set[_Subscription]] = {i: set() for i in range(MAX_LENSES)}
        self._last_gop: dict[int, list[bytes]] = {i: [] for i in range(MAX_LENSES)}
        self._proc: subprocess.Popen[bytes] | None = None
        self._reader: threading.Thread | None = None
        self._last_active = 0.0
        self._stop = False
        self._api_token = ""
        self._lens_tokens: dict[int, str] = {}
        self._device_info: tuple | None = None

    def load_config(self) -> None:
        ae.load_vendor_runtime()
        opts = ae.load_options()
        tok = str(opts.get("api_token") or "")
        if not tok:
            raise RuntimeError("missing api_token in options.json")
        selected = ae.enumerate_account()
        match = [(a, d) for a, d in selected if a == CAMERA_ALIAS]
        if not match:
            raise RuntimeError(f"camera alias {CAMERA_ALIAS!r} not in account selection")
        alias, device = match[0]
        pw = ae.select_camera_password(
            device.device_password, ae.configured_camera_password(alias, opts)
        )
        cid = ae.resolve_client_id(device.uid)
        pc_fields = ae.pc_client_fields(alias, device, cid, opts)
        with self._lock:
            self._api_token = tok
            self._lens_tokens = {
                i: stream_token(tok, f"{CAMERA_ALIAS}_lens{i}") for i in range(MAX_LENSES)
            }
            self._device_info = (alias, device, pw, cid, pc_fields)
        print(f"three_lens_ready alias={alias} uid={device.uid} port={PORT}", flush=True)

    def authorized_api(self, auth_header: str | None) -> bool:
        with self._lock:
            tok = self._api_token
        return isinstance(auth_header, str) and bool(tok) and hmac.compare_digest(
            auth_header, f"Bearer {tok}"
        )

    def authorized_lens(self, lens_id: int, token: str | None) -> bool:
        if not isinstance(token, str):
            return False
        with self._lock:
            expected = self._lens_tokens.get(lens_id, "")
            api_tok = self._api_token
        return (bool(expected) and hmac.compare_digest(token, expected)) or (
            bool(api_tok) and hmac.compare_digest(token, api_tok)
        )

    def lens_url(self, host: str | None, lens_id: int) -> str:
        safe_host = host if host and re.fullmatch(r"[A-Za-z0-9.\-:]+", host) else f"127.0.0.1:{PORT}"
        with self._lock:
            tok = self._lens_tokens[lens_id]
        return f"http://{safe_host}/lens/{lens_id}/stream.ts?token={tok}"

    def acquire(self, lens_id: int) -> _Subscription:
        with self._lock:
            self._last_active = time.monotonic()
            sub = _Subscription(self, lens_id, list(self._last_gop[lens_id]))
            self._subs[lens_id].add(sub)
            if self._proc is None or self._proc.poll() is not None:
                self._start_locked()
            return sub

    def _unsubscribe(self, lens_id: int, sub: _Subscription) -> None:
        with self._lock:
            self._subs[lens_id].discard(sub)
            if sum(len(s) for s in self._subs.values()) == 0:
                self._last_active = time.monotonic()

    def idle_reaper(self) -> None:
        while not self._stop:
            time.sleep(2.0)
            with self._lock:
                total = sum(len(s) for s in self._subs.values())
                if total > 0:
                    self._last_active = time.monotonic()
                elif (
                    self._proc is not None
                    and self._proc.poll() is None
                    and time.monotonic() - self._last_active > IDLE_TIMEOUT
                ):
                    print("three_lens_idle_stop", flush=True)
                    self._stop_proc_locked()

    def _start_locked(self) -> None:
        assert self._device_info is not None
        alias, device, pw, cid, pc_fields = self._device_info
        try:
            creds = ae.load_wake_credentials(ae.VENDOR / "device_wakeup_server.dart")
            if creds is not None:
                import asyncio
                asyncio.run(ae.wake_camera(device.uid, creds, timeout=8.0))
        except Exception:
            pass
        sp = ae.get_service_parameter(cid)
        env = dict(ae.p2p_environment())
        env["OKAM_DEMUX"] = "1"
        self._last_gop = {i: [] for i in range(MAX_LENSES)}
        self._proc = open_stream_process(
            DEMUX_HELPER,
            str(ae.LIBRARY),
            cid,
            sp,
            pw,
            environment=env,
            **pc_fields,
        )
        print(f"three_lens_demux_started alias={alias}", flush=True)
        proc = self._proc
        if proc.stderr is not None:
            threading.Thread(target=self._drain_stderr, args=(proc.stderr,), daemon=True).start()
        self._reader = threading.Thread(target=self._read_loop, args=(proc,), daemon=True)
        self._reader.start()

    @staticmethod
    def _drain_stderr(stream) -> None:
        try:
            for _ in stream:
                pass
        except Exception:
            pass

    def _stop_proc_locked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _read_exact(self, stream, size: int) -> bytes | None:
        buf = bytearray()
        while len(buf) < size:
            chunk = stream.read(size - len(buf))
            if not chunk:
                return None
            buf.extend(chunk)
        return bytes(buf)

    def _read_loop(self, proc: subprocess.Popen[bytes]) -> None:
        assert proc.stdout is not None
        try:
            while not self._stop:
                hdr = self._read_exact(proc.stdout, 5)
                if hdr is None:
                    break
                lens_id, length = struct.unpack("<BI", hdr)
                if length == 0 or length > 4 * 1024 * 1024:
                    break
                payload = self._read_exact(proc.stdout, length)
                if payload is None:
                    break
                if lens_id < MAX_LENSES:
                    with self._lock:
                        gop = self._last_gop[lens_id]
                        if _is_idr_frame(payload):
                            gop = [payload]
                        elif gop and len(gop) < 45:
                            gop.append(payload)
                        self._last_gop[lens_id] = gop
                        targets = list(self._subs[lens_id])
                    for sub in targets:
                        sub.push(payload)
        except Exception as exc:
            print(f"three_lens_reader_error err={exc}", flush=True)
        finally:
            with self._lock:
                still_needed = sum(len(s) for s in self._subs.values()) > 0
                if self._proc is proc:
                    self._stop_proc_locked()
                    if still_needed and not self._stop:
                        print("three_lens_restarting", flush=True)
                        try:
                            self._start_locked()
                        except Exception as exc:
                            print(f"three_lens_restart_failed err={exc}", flush=True)
                            for sset in self._subs.values():
                                for sub in list(sset):
                                    sub.close()

    def shutdown(self) -> None:
        self._stop = True
        with self._lock:
            self._stop_proc_locked()
            for sset in self._subs.values():
                for sub in list(sset):
                    sub.close()


HUB = DemuxHub()
LENS_RE = re.compile(r"^/lens/([0-2])/stream\.ts$")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        return

    def _json(self, code: int, payload: object) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        if parsed.path == "/health":
            self._json(200, {"service": "okam-3lens", "ok": True, "lenses": [0, 1, 2]})
            return
        if parsed.path == "/sources":
            if not HUB.authorized_api(self.headers.get("Authorization")):
                self._json(401, {"error": "unauthorized"})
                return
            host = self.headers.get("Host")
            self._json(
                200,
                {str(i): HUB.lens_url(host, i) for i in range(MAX_LENSES)},
            )
            return
        m = LENS_RE.fullmatch(parsed.path)
        if m is None:
            self._json(404, {"error": "not_found"})
            return
        lens_id = int(m.group(1))
        tok = parse_qs(parsed.query).get("token", [None])[0]
        if not HUB.authorized_lens(lens_id, tok):
            self._json(401, {"error": "unauthorized"})
            return
        sub = HUB.acquire(lens_id)
        try:
            muxer = subprocess.Popen(
                [
                    str(ae.FFMPEG),
                    "-hide_banner",
                    "-loglevel", "error",
                    "-fflags", "+genpts",
                    "-use_wallclock_as_timestamps", "1",
                    "-f", "h264",
                    "-i", "pipe:0",
                    "-c:v", "copy",
                    "-f", "mpegts",
                    "-muxdelay", "0",
                    "-muxpreload", "0",
                    "pipe:1",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=0,
            )
        except OSError:
            sub.close()
            self._json(503, {"error": "muxer_failed"})
            return

        assert muxer.stdin is not None and muxer.stdout is not None
        self.send_response(200)
        self.send_header("Content-Type", "video/mp2t")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        def feed() -> None:
            try:
                for frame in sub:
                    muxer.stdin.write(frame)  # type: ignore[union-attr]
                    muxer.stdin.flush()  # type: ignore[union-attr]
            except Exception:
                pass
            finally:
                try:
                    muxer.stdin.close()  # type: ignore[union-attr]
                except OSError:
                    pass

        feeder = threading.Thread(target=feed, daemon=True)
        feeder.start()
        try:
            while True:
                pkt = muxer.stdout.read(16384)
                if not pkt:
                    break
                self.wfile.write(pkt)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionError, OSError):
            pass
        finally:
            sub.close()
            try:
                muxer.terminate()
                muxer.wait(timeout=2)
            except Exception:
                try:
                    muxer.kill()
                except Exception:
                    pass


def main() -> int:
    HUB.load_config()
    threading.Thread(target=HUB.idle_reaper, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)

    def _stop(_sig: int, _frame: object) -> None:
        HUB.shutdown()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    try:
        server.serve_forever()
    finally:
        HUB.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
