"""Gigaclear network speed — measure line performance for Vestaboard Note."""

from __future__ import annotations

import logging
import re
import socket
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Tuple

from src.plugins.base import PluginBase, PluginResult

logger = logging.getLogger(__name__)

NOTE_WIDTH = 15
# Cloudflare returned HTTP 403 for individual requests above 10 MB in NAS testing.
# Keep a conservative 8 MB ceiling per HTTP request.
MAX_REQUEST_BYTES = 8_000_000
MAX_PARALLEL_CONNECTIONS = 64
# Keep the in-progress state visible long enough for a normal board poll/render
# to publish it, even when the measurements finish between two display ticks.
MIN_TESTING_DISPLAY_SECONDS = 0
# Give the app preview time to render the yellow testing state before network I/O.
TEST_STARTUP_DELAY_SECONDS = 2
# Wall-clock limit for the complete download/upload test.
MAX_TEST_DURATION_SECONDS = 90
DEFAULT_REQUEST_TIMEOUT_SECONDS = 20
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


def _download_single_test(payload_bytes: int, timeout: int) -> Tuple[int, float]:
    url = f"{CF_DOWN}?bytes={payload_bytes}"
    req = urllib.request.Request(url, headers={"User-Agent": PLUGIN_UA})
    total = 0
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        while True:
            chunk = resp.read(64 * 1024)
            if not chunk:
                break
            total += len(chunk)
    return total, 0.0


def _upload_single_test(payload_bytes: int, timeout: int) -> Tuple[int, float]:
    size = max(1, payload_bytes)
    data = b"0" * min(size, 1024 * 1024)
    body = data * (size // len(data)) + data[: size % len(data)]
    req = urllib.request.Request(
        CF_UP,
        data=body,
        method="POST",
        headers={
            "User-Agent": PLUGIN_UA,
            "Content-Type": "application/octet-stream",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read()
    return len(body), 0.0


def _effective_connections(payload_bytes: int, requested_connections: int = 4) -> int:
    """Scale connection count so no individual HTTP transfer exceeds 8 MB."""
    if payload_bytes <= 0:
        return 1
    requested = max(1, min(8, int(requested_connections)))
    required = (payload_bytes + MAX_REQUEST_BYTES - 1) // MAX_REQUEST_BYTES
    return max(1, min(MAX_PARALLEL_CONNECTIONS, max(requested, required)))


def _parallel_transfer(
    single_test: Callable[[int, int], Tuple[int, float]],
    payload_bytes: int,
    timeout: int,
    connections: int = 4,
) -> Tuple[float, int, float]:
    """Measure aggregate throughput across concurrent TCP/HTTP connections."""
    connections = min(_effective_connections(payload_bytes, connections), payload_bytes)
    sizes = [payload_bytes // connections] * connections
    for i in range(payload_bytes % connections):
        sizes[i] += 1
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=connections) as pool:
        results = list(pool.map(lambda size: single_test(size, timeout), sizes))
    elapsed = time.perf_counter() - started
    total = sum(transferred for transferred, _ in results)
    return _mbps(total, elapsed), total, elapsed


def _download_test(payload_bytes: int, timeout: int = 120, connections: int = 4) -> Tuple[float, int, float]:
    """Download one total payload over several parallel connections."""
    return _parallel_transfer(_download_single_test, payload_bytes, timeout, connections)


def _upload_test(payload_bytes: int, timeout: int = 120, connections: int = 4) -> Tuple[float, int, float]:
    """Upload one total payload over several parallel connections."""
    return _parallel_transfer(_upload_single_test, payload_bytes, timeout, connections)


def _repeated_test(
    test: Callable[[int, int, int], Tuple[float, int, float]],
    payload_bytes: int,
    samples: int,
    timeout: int,
    connections: int,
) -> Tuple[float, int, float, float, float]:
    """Run independent transfers and return median Mbps plus totals and range.

    Median throughput resists one-off slow/fast requests. Bytes and elapsed
    time are totals across all completed samples for transparent diagnostics.
    """
    rates: List[float] = []
    total_bytes = 0
    total_seconds = 0.0
    for index in range(samples):
        rate, transferred, elapsed = test(payload_bytes, timeout=timeout, connections=connections)
        if transferred <= 0 or elapsed <= 0 or rate <= 0:
            raise RuntimeError(f"sample {index + 1} returned no measurable transfer")
        rates.append(rate)
        total_bytes += transferred
        total_seconds += elapsed
    return (
        float(statistics.median(rates)),
        total_bytes,
        total_seconds,
        min(rates),
        max(rates),
    )


def _speed_colour(
    mbps: float, expected: float = 250.0, tolerance_percent: float = 15.0
) -> str:
    """Green when measured speed is within the configured tolerance of target."""
    tolerance = tolerance_percent / 100.0
    lower = expected * (1.0 - tolerance)
    upper = expected * (1.0 + tolerance)
    return GREEN if lower <= mbps <= upper else RED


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
    expected_speed_mbps: float = 250.0,
    tolerance_percent: float = 15.0,
) -> Tuple[str, str, str, str]:
    """
    Vestaboard Note 15×3 layout.

    Row 1: GIGACLEAR SPEED
    Row 2: status tile + DOWN + integer Mbps
    Row 3: status tile + UP + integer Mbps

    Each status tile is assessed against the configured rated service speed
    and percentage tolerance. Values are right-aligned to the same column.
    """
    down_value = str(max(0, int(round(down_mbps))))[-3:].rjust(3)
    up_value = str(max(0, int(round(up_mbps))))[-3:].rjust(3)
    down_colour = _speed_colour(down_mbps, expected_speed_mbps, tolerance_percent)
    up_colour = _speed_colour(up_mbps, expected_speed_mbps, tolerance_percent)

    row1 = _pad("GIGACLEAR SPEED")
    row2 = f"{down_colour} DOWN  {down_value}mbps"
    row3 = f"{up_colour} UP    {up_value}mbps"

    block = f"{row1}\n{row2}\n{row3}"
    return block, row1, row2, row3


class GigaclearNetworkSpeedPlugin(PluginBase):
    """Measure download/upload throughput (Mbps) with configurable payload size."""

    def __init__(self, manifest: Dict[str, Any]):
        super().__init__(manifest)
        self._test_lock = threading.Lock()
        self._test_running = False
        self._test_result: PluginResult | None = None
        self._test_started_at = 0.0
        self._worker_active = False
        self._active_run_id = 0
        self._test_watchdog: threading.Timer | None = None
        self._last_test_finished = 0.0
        self._force_run_pending = False

    def _testing_result(self) -> PluginResult:
        """A valid three-row Note payload shown while the background test runs."""
        row1 = _pad("GIGACLEAR SPEED")
        row2 = f"{YELLOW} DOWN  ???mbps"
        row3 = f"{YELLOW} UP    ???mbps"
        return PluginResult(
            available=True,
            data={
                "note_row1": row1,
                "note_row2": row2,
                "note_row3": row3,
                "note_block": f"{row1}\n{row2}\n{row3}",
                "quality": "TESTING",
                "summary": "Gigaclear speed test in progress",
                "isp_label": "Gigaclear",
                "test_server": "Cloudflare",
                "window_status": "TESTING",
                "in_test_window": "YES",
                "run_test_now": "YES" if self.config.get("run_test_now") else "NO",
            },
        )

    def _timeout_test(self, run_id: int) -> None:
        """Publish a visible failure if the complete test exceeds its deadline."""
        with self._test_lock:
            if run_id != self._active_run_id or not self._test_running:
                return
            row1 = _pad("GIGACLEAR SPEED")
            row2 = f"{RED} DOWN  FAILED  "
            row3 = f"{RED} UP    FAILED  "
            self._test_result = PluginResult(available=True, data={
                "note_row1": row1, "note_row2": row2, "note_row3": row3,
                "note_block": f"{row1}\\n{row2}\\n{row3}",
                "quality": "TIMEOUT", "summary": "Gigaclear speed test timed out",
                "window_status": "TIMEOUT",
                "error": f"Speed test exceeded {MAX_TEST_DURATION_SECONDS} seconds",
                "isp_label": "Gigaclear", "test_server": "Cloudflare",
            }))
            self._last_test_finished = time.monotonic()
            self._test_running = False
            logger.error("Gigaclear speed test exceeded %s seconds", MAX_TEST_DURATION_SECONDS)

    def _run_test_worker(self, run_id: int) -> None:
        """Run measurements; a late worker must not overwrite a timeout result."""
        try:
            if TEST_STARTUP_DELAY_SECONDS > 0:
                time.sleep(TEST_STARTUP_DELAY_SECONDS)
            result = self._perform_test()
        except Exception as exc:
            logger.exception("Gigaclear background test failed")
            result = PluginResult(available=False, error=str(exc)[:120])
        finally:
            with self._test_lock:
                if run_id == self._active_run_id:
                    if self._test_running:
                        self._test_result = result
                        self._last_test_finished = time.monotonic()
                        self._test_running = False
                    self._worker_active = False
                    if self._test_watchdog is not None:
                        self._test_watchdog.cancel()
                        self._test_watchdog = None

    def fetch_data(self) -> PluginResult:
        """Return a testing Note immediately, then the completed result on a later render tick."""
        start_time = str(self.config.get("start_time", "08:15") or "08:15")
        end_time = str(self.config.get("end_time", "18:00") or "18:00")
        force_run = bool(self.config.get("run_test_now", False))
        in_window = _within_test_window(datetime.now().astimezone(), start_time, end_time)
        if force_run:
            in_window = True

        with self._test_lock:
            if self._test_running:
                return self._testing_result()
            # Do not start another run while a timed-out network worker unwinds.
            if self._worker_active:
                return self._test_result or self._testing_result()

            # Check for a new run before applying the completed-result display hold,
            # so an explicit manual request is never delayed by the previous result.
            now = time.monotonic()
            interval = max(300, int(self.config.get("refresh_seconds", 3600) or 3600))
            due = self._force_run_pending or (
                in_window
                and (
                    self._last_test_finished == 0.0
                    or now - self._last_test_finished >= interval
                )
            )

            # Keep the yellow state visible for a generous preview refresh window.
            if self._test_result is not None and not self._force_run_pending:
                elapsed = now - self._test_started_at
                if elapsed < MIN_TESTING_DISPLAY_SECONDS:
                    return self._testing_result()

            if due and (in_window or self._force_run_pending):
                self._test_running = True
                self._worker_active = True
                self._active_run_id += 1
                run_id = self._active_run_id
                self._test_started_at = now
                self._force_run_pending = False
                self._test_result = None
                self._test_watchdog = threading.Timer(
                    MAX_TEST_DURATION_SECONDS, self._timeout_test, args=(run_id,)
                )
                self._test_watchdog.daemon = True
                self._test_watchdog.start()
                worker = threading.Thread(
                    target=self._run_test_worker,
                    args=(run_id,),
                    name="gigaclear-speed-test",
                    daemon=True,
                )
                worker.start()
                return self._testing_result()

            if self._test_result is not None:
                return self._test_result

        if not in_window:
            if _LAST_RESULT:
                data = dict(_LAST_RESULT)
                data["in_test_window"] = "NO"
                data["window_status"] = "OUTSIDE"
                data["start_time"] = start_time
                data["end_time"] = end_time
                return PluginResult(available=True, data=data)
            return PluginResult(
                available=False,
                error=f"Outside test window {start_time}–{end_time}",
                data={"in_test_window": "NO", "window_status": "OUTSIDE"},
            )

        return self._testing_result()

    @property
    def plugin_id(self) -> str:
        return "gigaclear_network_speed"

    def validate_config(self, config: Dict[str, Any]) -> List[str]:
        errors: List[str] = []
        payload = config.get("payload_mb", 50)
        if not isinstance(payload, (int, float)) or payload < 1 or payload > 500:
            errors.append("payload_mb must be a number between 1 and 500")
        upload_payload = config.get("upload_payload_mb", 50)
        if not isinstance(upload_payload, (int, float)) or upload_payload < 1 or upload_payload > 100:
            errors.append("upload_payload_mb must be a number between 1 and 100")
        samples = config.get("sample_count", 3)
        if not isinstance(samples, int) or isinstance(samples, bool) or samples < 2 or samples > 5:
            errors.append("sample_count must be an integer between 2 and 5")
        connections = config.get("parallel_connections", 4)
        if not isinstance(connections, int) or isinstance(connections, bool) or connections < 1 or connections > 8:
            errors.append("parallel_connections must be an integer between 1 and 8")
        expected_speed = config.get("expected_speed_mbps", 250)
        if (not isinstance(expected_speed, (int, float)) or isinstance(expected_speed, bool)
                or not 1 <= expected_speed <= 10000):
            errors.append("expected_speed_mbps must be a number between 1 and 10000")
        tolerance = config.get("tolerance_percent", 15)
        if (not isinstance(tolerance, (int, float)) or isinstance(tolerance, bool)
                or not 0 <= tolerance <= 100):
            errors.append("tolerance_percent must be a number between 0 and 100")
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
        """Schedule a fresh run when test settings change; treat Run test now as one-shot."""
        changed = {key for key in set(old_config) | set(new_config) if old_config.get(key) != new_config.get(key)}
        if "run_test_now" in changed:
            self._force_run_pending = bool(new_config.get("run_test_now"))
        elif changed:
            self._force_run_pending = True
        try:
            self.clear_cache()
        except Exception:
            pass

    def _perform_test(self) -> PluginResult:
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

            payload_mb = int(self.config.get("payload_mb", 50) or 30)
            payload_mb = max(1, min(500, payload_mb))
            payload_bytes = payload_mb * 1_000_000  # decimal MB, matching ISP Mbps
            run_download = bool(self.config.get("run_download", True))
            run_upload = bool(self.config.get("run_upload", True))
            upload_mb = int(self.config.get("upload_payload_mb", 50) or 30)
            upload_mb = max(1, min(100, upload_mb))
            upload_bytes = upload_mb * 1_000_000
            sample_count = int(self.config.get("sample_count", 3) or 3)
            sample_count = max(2, min(5, sample_count))
            parallel_connections = int(self.config.get("parallel_connections", 4) or 4)
            parallel_connections = max(1, min(8, parallel_connections))
            # Existing saved FiestaBoard settings may still request four connections.
            # Automatically raise the effective count as needed to keep each request <= 8 MB.
            effective_counts = []
            if run_download:
                effective_counts.append(_effective_connections(payload_bytes, parallel_connections))
            if run_upload:
                effective_counts.append(_effective_connections(upload_bytes, parallel_connections))
            parallel_connections = max(effective_counts or [parallel_connections])
            timeout = int(self.config.get("timeout_seconds", DEFAULT_REQUEST_TIMEOUT_SECONDS) or DEFAULT_REQUEST_TIMEOUT_SECONDS)
            timeout = max(10, min(30, timeout))

            expected_speed_mbps = float(self.config.get("expected_speed_mbps", 250))
            tolerance_percent = float(self.config.get("tolerance_percent", 15))
            acceptable_min_mbps = expected_speed_mbps * (1.0 - tolerance_percent / 100.0)
            acceptable_max_mbps = expected_speed_mbps * (1.0 + tolerance_percent / 100.0)

            ping_ms, jitter_ms = _measure_latency()

            down_mbps = 0.0
            down_bytes = 0
            down_secs = 0.0
            down_min = 0.0
            down_max = 0.0
            if run_download:
                try:
                    down_mbps, down_bytes, down_secs, down_min, down_max = _repeated_test(
                        _download_test, payload_bytes, sample_count, timeout, parallel_connections
                    )
                except Exception as e:
                    logger.warning("download test failed: %s", e)
                    return PluginResult(available=False, error=f"Download test failed: {e}"[:120])

            up_mbps = 0.0
            up_bytes = 0
            up_secs = 0.0
            up_min = 0.0
            up_max = 0.0
            if run_upload:
                try:
                    up_mbps, up_bytes, up_secs, up_min, up_max = _repeated_test(
                        _upload_test, upload_bytes, sample_count, timeout, parallel_connections
                    )
                except Exception as e:
                    logger.warning("upload test failed: %s", e)
                    # Keep download results if upload fails
                    up_mbps = 0.0

            block, r1, r2, r3 = _format_note(
                down_mbps, up_mbps, ping_ms, payload_mb,
                expected_speed_mbps, tolerance_percent,
            )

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
                "sample_count": str(sample_count),
                "parallel_connections": str(parallel_connections),
                "download_mbps_min": f"{down_min:.2f}",
                "download_mbps_max": f"{down_max:.2f}",
                "upload_mbps_min": f"{up_min:.2f}",
                "upload_mbps_max": f"{up_max:.2f}",
                "download_colour": _speed_colour(down_mbps, expected_speed_mbps, tolerance_percent),
                "upload_colour": _speed_colour(up_mbps, expected_speed_mbps, tolerance_percent),
                "expected_speed_mbps": str(expected_speed_mbps),
                "tolerance_percent": str(tolerance_percent),
                "acceptable_min_mbps": f"{acceptable_min_mbps:.2f}",
                "acceptable_max_mbps": f"{acceptable_max_mbps:.2f}",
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
