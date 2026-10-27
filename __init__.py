"""Gigaclear network speed — measure line performance for Vestaboard Note."""

from __future__ import annotations

import logging
import re
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from src.plugins.base import PluginBase, PluginResult

logger = logging.getLogger(__name__)

NOTE_WIDTH = 15
PLUGIN_UA = "FiestaBoard-Gigaclear-Speed/1.0 (+https://fiestaboard.app)"

# Cloudflare public speed endpoints (no API key)
CF_DOWN = "https://speed.cloudflare.com/__down"
CF_UP = "https://speed.cloudflare.com/__up"
# UK-friendly latency target (Cloudflare edge)
LATENCY_HOST = "1.1.1.1"
LATENCY_PORT = 443

RED = "{63}"
ORANGE = "{64}"
YELLOW = "{65}"
GREEN = "{66}"
BLUE = "{67}"
VIOLET = "{68}"

# In-memory last successful result (survives within process between outside-window fetches)
_LAST_RESULT: Dict[str, Any] = {}


def _parse_hhmm(value: str, default: str) -> Tuple[int, int]:
    """Parse 'HH:MM' or 'H.MM' / 'H:MM' into (hour, minute)."""
    raw = (value or default).strip().replace(".", ":")
    parts = raw.split(":")
    try:
        h = int(parts[0])
        m = int(parts[1]) if len(parts) > 1 else 0
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError
        return h, m
    except (ValueError, IndexError):
        dh, dm = default.replace(".", ":").split(":")
        return int(dh), int(dm)


def _minutes_since_midnight(h: int, m: int) -> int:
    return h * 60 + m


def _within_test_window(now: datetime, start: str, end: str) -> bool:
    """True if local time is between start and end (inclusive), default 08:15–18:00."""
    sh, sm = _parse_hhmm(start, "08:15")
    eh, em = _parse_hhmm(end, "18:00")
    cur = _minutes_since_midnight(now.hour, now.minute)
    s = _minutes_since_midnight(sh, sm)
    e = _minutes_since_midnight(eh, em)
    if s <= e:
        return s <= cur <= e
    # Window crosses midnight
    return cur >= s or cur <= e



def _tile_len(s: str) -> int:
    codes = re.findall(r"\{\d{2}\}", s)
    stripped = re.sub(r"\{\d{2}\}", "", s)
    return len(stripped) + len(codes)


def _pad(s: str, width: int = NOTE_WIDTH) -> str:
    return (s or "")[:width].ljust(width)


def _mbps(bytes_transferred: int, seconds: float) -> float:
    if seconds <= 0:
        return 0.0
    return (bytes_transferred * 8) / (seconds * 1_000_000)


def _measure_latency(host: str = LATENCY_HOST, port: int = LATENCY_PORT, samples: int = 3) -> Tuple[float, float]:
    """TCP connect latency in ms; returns (avg_ms, jitter_ms)."""
    times: List[float] = []
    for _ in range(max(1, samples)):
        try:
            t0 = time.perf_counter()
            s = socket.create_connection((host, port), timeout=3)
            s.close()
            times.append((time.perf_counter() - t0) * 1000.0)
        except OSError:
            continue
    if not times:
        return 0.0, 0.0
    avg = sum(times) / len(times)
    if len(times) == 1:
        return avg, 0.0
    mean = avg
    variance = sum((t - mean) ** 2 for t in times) / len(times)
    jitter = variance ** 0.5
    return avg, jitter


def _download_test(payload_bytes: int, timeout: int = 120) -> Tuple[float, int, float]:
    """
    Download payload_bytes from Cloudflare speed endpoint.
    Returns (mbps, bytes_read, elapsed_seconds).
    """
    url = f"{CF_DOWN}?bytes={payload_bytes}"
    req = urllib.request.Request(url, headers={"User-Agent": PLUGIN_UA})
    t0 = time.perf_counter()
    total = 0
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        while True:
            chunk = resp.read(64 * 1024)
            if not chunk:
                break
            total += len(chunk)
    elapsed = time.perf_counter() - t0
    return _mbps(total, elapsed), total, elapsed


def _upload_test(payload_bytes: int, timeout: int = 120) -> Tuple[float, int, float]:
    """
    Upload payload_bytes to Cloudflare speed endpoint.
    Returns (mbps, bytes_sent, elapsed_seconds).
    """
    # Cap upload body to avoid excessive memory; stream in chunks via BytesIO-like
    size = max(1, payload_bytes)
    # Use a memory-efficient generator-backed body
    data = b"0" * min(size, 1024 * 1024)  # 1 MiB pattern
    repeats = size // len(data)
    remainder = size % len(data)
    body = data * repeats + data[:remainder]

    req = urllib.request.Request(
        CF_UP,
        data=body,
        method="POST",
        headers={
            "User-Agent": PLUGIN_UA,
            "Content-Type": "application/octet-stream",
        },
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read()
    elapsed = time.perf_counter() - t0
    return _mbps(len(body), elapsed), len(body), elapsed


def _speed_colour(mbps: float, expected: float = 100.0) -> str:
    """Colour tile based on throughput relative to a soft baseline."""
    if mbps <= 0:
        return RED
    ratio = mbps / max(expected, 1.0)
    if ratio >= 0.7:
        return GREEN
    if ratio >= 0.35:
        return YELLOW
    if ratio >= 0.15:
        return ORANGE
    return RED


def _fmt_mbps(v: float) -> str:
    if v >= 100:
        return f"{v:.0f}"
    if v >= 10:
        return f"{v:.1f}"
    return f"{v:.2f}"


def _format_note(
    down_mbps: float,
    up_mbps: float,
    ping_ms: float,
    payload_mb: int,
) -> Tuple[str, str, str, str]:
    """
    Note 15×3 — every row ≤ 15 tiles.

      {66} D 940 Mbps
      {63} U 110 Mbps
      12ms 30MB
    """
    dc = _speed_colour(down_mbps)
    uc = _speed_colour(up_mbps)

    d_txt = f" D {_fmt_mbps(down_mbps)} Mbps"
    # 1 colour + text ≤ 15 tiles → text budget 14
    d_txt = d_txt[:14].ljust(14)
    row1 = f"{dc}{d_txt}"
    while _tile_len(row1) > NOTE_WIDTH and len(d_txt) > 0:
        d_txt = d_txt[:-1]
        row1 = f"{dc}{d_txt.ljust(14)[:14]}"

    u_txt = f" U {_fmt_mbps(up_mbps)} Mbps"[:14].ljust(14)
    row2 = f"{uc}{u_txt}"
    while _tile_len(row2) > NOTE_WIDTH and len(u_txt) > 0:
        u_txt = u_txt[:-1]
        row2 = f"{uc}{u_txt.ljust(14)[:14]}"

    ping_s = f"{ping_ms:.0f}ms" if ping_ms > 0 else "--ms"
    row3 = _pad(f"{ping_s} {payload_mb}MB")

    block = f"{row1}\n{row2}\n{row3}"
    return block, row1, row2, row3


class GigaclearNetworkSpeedPlugin(PluginBase):
    """Measure download/upload throughput (Mbps) with configurable payload size."""

    @property
    def plugin_id(self) -> str:
        return "gigaclear_network_speed"

    def validate_config(self, config: Dict[str, Any]) -> List[str]:
        errors: List[str] = []
        payload = config.get("payload_mb", 30)
        if not isinstance(payload, (int, float)) or payload < 1 or payload > 500:
            errors.append("payload_mb must be a number between 1 and 500")
        refresh = config.get("refresh_seconds", 3600)
        if not isinstance(refresh, int) or refresh < 300:
            errors.append("refresh_seconds must be an integer >= 300 (interval between tests)")
        for key in ("run_upload", "run_download", "run_test_now"):
            if key in config and not isinstance(config[key], bool):
                errors.append(f"{key} must be a boolean")
        for key, default in (("start_time", "08:15"), ("end_time", "18:00")):
            val = config.get(key, default)
            if not isinstance(val, str):
                errors.append(f"{key} must be a string like HH:MM")
                continue
            try:
                _parse_hhmm(val, default)
            except Exception:
                errors.append(f"{key} must be HH:MM (e.g. 08:15)")
        return errors

    def on_config_change(self, old_config: Dict[str, Any], new_config: Dict[str, Any]) -> None:
        """Clear cache on any config save so 'Run test now' takes effect immediately."""
        try:
            self.clear_cache()
        except Exception:
            pass

    def fetch_data(self) -> PluginResult:
        global _LAST_RESULT
        try:
            start_time = str(self.config.get("start_time", "08:15") or "08:15")
            end_time = str(self.config.get("end_time", "18:00") or "18:00")
            force_run = bool(self.config.get("run_test_now", False))
            # Use local time for the daily window
            now_local = datetime.now().astimezone()
            in_window = _within_test_window(now_local, start_time, end_time)

            # run_test_now: bypass schedule and execute a full speed test
            if force_run:
                in_window = True

            if not in_window:
                # Outside schedule: return last result if any, else a clear status
                if _LAST_RESULT:
                    data = dict(_LAST_RESULT)
                    data["in_test_window"] = "NO"
                    data["window_status"] = "OUTSIDE"
                    data["start_time"] = start_time
                    data["end_time"] = end_time
                    data["last_updated"] = data.get("last_updated", "")
                    return PluginResult(available=True, data=data)
                return PluginResult(
                    available=False,
                    error=f"Outside test window {start_time}–{end_time}",
                    data={
                        "in_test_window": "NO",
                        "window_status": "OUTSIDE",
                        "start_time": start_time,
                        "end_time": end_time,
                    },
                )

            payload_mb = int(self.config.get("payload_mb", 30) or 30)
            payload_mb = max(1, min(500, payload_mb))
            payload_bytes = payload_mb * 1000 * 1000  # decimal MB for ISP-style figures
            run_download = bool(self.config.get("run_download", True))
            run_upload = bool(self.config.get("run_upload", True))
            # Upload uses same size by default but can be heavy; allow smaller upload
            upload_mb = int(self.config.get("upload_payload_mb", min(payload_mb, 10)) or min(payload_mb, 10))
            upload_mb = max(1, min(100, upload_mb))
            upload_bytes = upload_mb * 1000 * 1000
            timeout = int(self.config.get("timeout_seconds", 120) or 120)
            timeout = max(30, min(600, timeout))

            ping_ms, jitter_ms = _measure_latency()

            down_mbps = 0.0
            down_bytes = 0
            down_secs = 0.0
            if run_download:
                try:
                    down_mbps, down_bytes, down_secs = _download_test(payload_bytes, timeout=timeout)
                except Exception as e:
                    logger.warning("download test failed: %s", e)
                    return PluginResult(available=False, error=f"Download test failed: {e}"[:120])

            up_mbps = 0.0
            up_bytes = 0
            up_secs = 0.0
            if run_upload:
                try:
                    up_mbps, up_bytes, up_secs = _upload_test(upload_bytes, timeout=timeout)
                except Exception as e:
                    logger.warning("upload test failed: %s", e)
                    # Keep download results if upload fails
                    up_mbps = 0.0

            block, r1, r2, r3 = _format_note(down_mbps, up_mbps, ping_ms, payload_mb)

            # Quality label
            if down_mbps >= 500:
                quality = "EXCELLENT"
            elif down_mbps >= 100:
                quality = "GOOD"
            elif down_mbps >= 30:
                quality = "OK"
            elif down_mbps > 0:
                quality = "SLOW"
            else:
                quality = "FAIL"

            data = {
                "download_mbps": f"{down_mbps:.2f}",
                "upload_mbps": f"{up_mbps:.2f}",
                "download_mbps_int": str(int(round(down_mbps))),
                "upload_mbps_int": str(int(round(up_mbps))),
                "ping_ms": f"{ping_ms:.1f}",
                "ping_ms_int": str(int(round(ping_ms))),
                "jitter_ms": f"{jitter_ms:.1f}",
                "payload_mb": str(payload_mb),
                "upload_payload_mb": str(upload_mb),
                "download_bytes": str(down_bytes),
                "upload_bytes": str(up_bytes),
                "download_seconds": f"{down_secs:.2f}",
                "upload_seconds": f"{up_secs:.2f}",
                "download_colour": _speed_colour(down_mbps),
                "upload_colour": _speed_colour(up_mbps),
                "quality": quality,
                "isp_label": "Gigaclear",
                "test_server": "Cloudflare",
                "note_row1": r1,
                "note_row2": r2,
                "note_row3": r3,
                "note_block": block,
                "summary": f"D {_fmt_mbps(down_mbps)} U {_fmt_mbps(up_mbps)} Mbps"[:40],
                "start_time": start_time,
                "end_time": end_time,
                "in_test_window": "YES",
                "window_status": "FORCED" if force_run else "ACTIVE",
                "run_test_now": "YES" if force_run else "NO",
                "interval_seconds": str(int(self.config.get("refresh_seconds", 3600) or 3600)),
                "last_updated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            }
            _LAST_RESULT = dict(data)
            return PluginResult(available=True, data=data)
        except Exception as e:
            logger.exception("gigaclear_network_speed error")
            return PluginResult(available=False, error=str(e)[:120])
