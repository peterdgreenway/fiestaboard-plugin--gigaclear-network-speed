"""Tests for gigaclear_network_speed plugin."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

fake_base = ModuleType("src.plugins.base")


class PluginBase:
    def __init__(self, manifest=None):
        self.manifest = manifest or {}
        self.config = {}

    def clear_cache(self):
        pass


class PluginResult:
    def __init__(self, available=True, data=None, error=None):
        self.available = available
        self.data = data or {}
        self.error = error


fake_base.PluginBase = PluginBase
fake_base.PluginResult = PluginResult
sys.modules.setdefault("src", ModuleType("src"))
sys.modules.setdefault("src.plugins", ModuleType("src.plugins"))
sys.modules["src.plugins.base"] = fake_base

spec = importlib.util.spec_from_file_location(
    "gigaclear_network_speed",
    Path(__file__).resolve().parent.parent / "__init__.py",
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_plugin_id():
    assert mod.GigaclearNetworkSpeedPlugin({}).plugin_id == "gigaclear_network_speed"


def test_mbps_math():
    # 10_000_000 bytes in 1 second = 80 Mbps
    assert abs(mod._mbps(10_000_000, 1.0) - 80.0) < 0.01


def test_note_rows_max_15_and_integer_speeds_align():
    block, r1, r2, r3 = mod._format_note(250.0, 250.0, 12.0, 50)
    assert mod._tile_len(r1) == 15
    assert mod._tile_len(r2) == 15
    assert mod._tile_len(r3) == 15
    assert r1 == "GIGACLEAR SPEED"
    assert r2 == "{66} DOWN  250mbps"
    assert r3 == "{66} UP    250mbps"
    assert r2.index("mbps") == r3.index("mbps")
    assert block.splitlines() == [r1, r2, r3]


def test_speed_colour_uses_inclusive_plus_minus_15_percent_band():
    assert mod._speed_colour(212.5) == mod.GREEN
    assert mod._speed_colour(287.5) == mod.GREEN
    assert mod._speed_colour(212.49) == mod.RED
    assert mod._speed_colour(287.51) == mod.RED
    assert mod._speed_colour(250.0) == mod.GREEN
    assert mod._speed_colour(0.0) == mod.RED


def test_speed_colour_supports_custom_expected_speed_and_tolerance():
    assert mod._speed_colour(270.0, expected=300.0, tolerance_percent=10.0) == mod.GREEN
    assert mod._speed_colour(330.0, expected=300.0, tolerance_percent=10.0) == mod.GREEN
    assert mod._speed_colour(269.99, expected=300.0, tolerance_percent=10.0) == mod.RED
    assert mod._speed_colour(330.01, expected=300.0, tolerance_percent=10.0) == mod.RED


def test_note_format_uses_custom_expected_speed_and_tolerance():
    _, _, row2, row3 = mod._format_note(
        300.0, 260.0, 10.0, 50, expected_speed_mbps=300.0, tolerance_percent=10.0
    )
    assert row2 == "{66} DOWN  300mbps"
    assert row3 == "{63} UP    260mbps"


def test_download_and_upload_tiles_are_assessed_independently():
    _, _, row2, row3 = mod._format_note(250.0, 200.0, 10.0, 50)
    assert row2 == "{66} DOWN  250mbps"
    assert row3 == "{63} UP    200mbps"


def test_testing_note_has_requested_three_rows():
    p = mod.GigaclearNetworkSpeedPlugin({})
    result = p._testing_result()
    assert result.available
    assert result.data["note_row1"] == "GIGACLEAR SPEED"
    assert result.data["note_row2"] == "{65} DOWN  ???mbps"
    assert result.data["note_row3"] == "{65} UP    ???mbps"
    assert result.data["note_block"].splitlines() == [
        "GIGACLEAR SPEED", "{65} DOWN  ???mbps", "{65} UP    ???mbps"
    ]
    assert all(mod._tile_len(row) == 15 for row in result.data["note_block"].splitlines())


def test_fetch_data_returns_testing_note_without_blocking():
    p = mod.GigaclearNetworkSpeedPlugin({})
    p.config = {
        "start_time": "00:00",
        "end_time": "23:59",
        "refresh_seconds": 3600,
    }

    class DummyThread:
        def __init__(self, target, **kwargs):
            self.target = target
            self.started = False

        def start(self):
            self.started = True

    with patch.object(mod.threading, "Thread", DummyThread):
        result = p.fetch_data()

    assert result.available
    assert result.data["window_status"] == "TESTING"
    assert result.data["note_row1"] == "GIGACLEAR SPEED"
    assert result.data["note_row2"] == "{65} DOWN  ???mbps"
    assert result.data["note_row3"] == "{65} UP    ???mbps"
    assert p._test_running
    assert p._worker_active


def test_completed_result_is_published_immediately_after_worker_finishes():
    p = mod.GigaclearNetworkSpeedPlugin({})
    p.config = {"start_time": "00:00", "end_time": "23:59", "refresh_seconds": 3600}
    p._test_started_at = 100.0
    p._last_test_finished = 105.0
    p._test_result = mod.PluginResult(
        available=True,
        data={"note_row1": "GIGACLEAR SPEED", "note_row2": "{66} DOWN  250mbps"},
    )

    # Once the worker has completed, the next display refresh must publish its result.
    with patch.object(mod.time, "monotonic", return_value=106.0):
        completed = p.fetch_data()
    assert completed is p._test_result
    assert completed.data["note_row2"] == "{66} DOWN  250mbps"



def test_forced_second_test_starts_even_during_previous_display_hold():
    p = mod.GigaclearNetworkSpeedPlugin({})
    p.config = {"start_time": "00:00", "end_time": "23:59", "refresh_seconds": 3600}
    p._test_started_at = 100.0
    p._last_test_finished = 105.0
    p._test_result = mod.PluginResult(available=True, data={"window_status": "ACTIVE"})
    p._force_run_pending = True

    class DummyThread:
        def __init__(self, target, **kwargs):
            self.target = target
        def start(self):
            pass

    with patch.object(mod.threading, "Thread", DummyThread), patch.object(
        mod.time, "monotonic", return_value=120.0
    ):
        result = p.fetch_data()

    assert result.data["window_status"] == "TESTING"
    assert p._test_running
    assert p._test_result is None
    assert not p._force_run_pending


def test_scheduled_second_test_starts_after_interval():
    p = mod.GigaclearNetworkSpeedPlugin({})
    p.config = {"start_time": "00:00", "end_time": "23:59", "refresh_seconds": 300}
    p._test_started_at = 100.0
    p._last_test_finished = 100.0
    p._test_result = mod.PluginResult(available=True, data={"window_status": "ACTIVE"})

    class DummyThread:
        def __init__(self, target, **kwargs):
            self.target = target
        def start(self):
            pass

    with patch.object(mod.threading, "Thread", DummyThread), patch.object(
        mod.time, "monotonic", return_value=401.0
    ):
        result = p.fetch_data()

    assert result.data["window_status"] == "TESTING"
    assert p._test_running
    assert p._test_result is None

def test_worker_waits_two_seconds_before_measurement():
    p = mod.GigaclearNetworkSpeedPlugin({})
    result = mod.PluginResult(available=True, data={"window_status": "ACTIVE"})
    p._active_run_id = 1
    p._test_running = True
    p._worker_active = True
    with patch.object(mod.time, "sleep") as sleep, patch.object(
        p, "_perform_test", return_value=result
    ) as perform:
        p._run_test_worker(1)

    sleep.assert_called_once_with(2)
    perform.assert_called_once_with()
    assert p._test_result is result
    assert not p._test_running
    assert not p._worker_active


def test_timeout_publishes_failure_instead_of_permanent_testing_state():
    p = mod.GigaclearNetworkSpeedPlugin({})
    p._active_run_id = 7
    p._test_running = True
    p._worker_active = True
    with patch.object(mod.time, "monotonic", return_value=200.0):
        p._timeout_test(7)
    assert not p._test_running
    assert p._worker_active
    assert p._test_result.data["quality"] == "TIMEOUT"
    assert p._test_result.data["window_status"] == "TIMEOUT"
    assert p._test_result.data["note_row2"] == "{63} DOWN  FAILED  "
    assert p._test_result.data["note_row3"] == "{63} UP    FAILED  "


def test_stale_worker_cannot_overwrite_timeout_result():
    p = mod.GigaclearNetworkSpeedPlugin({})
    p._active_run_id = 3
    p._test_running = False
    p._worker_active = True
    timeout_result = mod.PluginResult(available=True, data={"quality": "TIMEOUT"})
    p._test_result = timeout_result
    with patch.object(mod.time, "sleep"), patch.object(
        p, "_perform_test",
        return_value=mod.PluginResult(available=True, data={"quality": "GOOD"})
    ):
        p._run_test_worker(3)
    assert p._test_result is timeout_result
    assert not p._worker_active


def test_default_payload_validation():
    p = mod.GigaclearNetworkSpeedPlugin({})
    assert p.validate_config({
        "payload_mb": 50,
        "upload_payload_mb": 50,
        "sample_count": 3,
        "parallel_connections": 4,
        "refresh_seconds": 3600,
    }) == []
    assert p.validate_config({"payload_mb": 0, "refresh_seconds": 3600})
    assert p.validate_config({"sample_count": 1})
    assert p.validate_config({"sample_count": 6})
    assert p.validate_config({"expected_speed_mbps": 0})
    assert p.validate_config({"expected_speed_mbps": 10001})
    assert p.validate_config({"tolerance_percent": -1})
    assert p.validate_config({"tolerance_percent": 101})
    assert p.validate_config({"expected_speed_mbps": 300, "tolerance_percent": 10}) == []


def test_parallel_transfer_splits_payload_without_losing_bytes():
    def fake_single(size, timeout):
        return size, 0.0

    rate, transferred, elapsed = mod._parallel_transfer(fake_single, 101, 30, 4)
    assert transferred == 101
    assert elapsed > 0
    assert rate > 0


def test_50mb_sample_auto_scales_to_safe_request_sizes():
    sizes = []

    def fake_single(size, timeout):
        sizes.append(size)
        return size, 0.0

    rate, transferred, elapsed = mod._parallel_transfer(
        fake_single, 50_000_000, 30, 4
    )
    assert transferred == 50_000_000
    assert len(sizes) == 7
    assert max(sizes) <= mod.MAX_REQUEST_BYTES
    assert elapsed > 0
    assert rate > 0


def test_repeated_test_uses_median_and_totals():
    rates = iter([(100.0, 1_000_000, 0.1), (300.0, 1_000_000, 0.1), (200.0, 1_000_000, 0.1)])

    def fake_test(payload, timeout, connections):
        return next(rates)

    result = mod._repeated_test(fake_test, 1_000_000, 3, 30, 4)
    assert result == (200.0, 3_000_000, 0.30000000000000004, 100.0, 300.0)


def test_fetch_mocked():
    p = mod.GigaclearNetworkSpeedPlugin({})
    p.config = {
        "payload_mb": 30,
        "upload_payload_mb": 5,
        "sample_count": 3,
        "run_download": True,
        "run_upload": True,
        "refresh_seconds": 3600,
        "expected_speed_mbps": 300,
        "tolerance_percent": 10,
    }
    with patch.object(mod, "_measure_latency", return_value=(12.5, 1.2)), patch.object(
        mod, "_download_test", return_value=(850.0, 30_000_000, 0.28)
    ) as download, patch.object(
        mod, "_upload_test", return_value=(100.0, 5_000_000, 0.4)
    ) as upload:
        r = p._perform_test()
    assert r.available
    assert r.data["payload_mb"] == "30"
    assert "850" in r.data["download_mbps"]
    assert r.data["download_bytes"] == "90000000"
    assert r.data["upload_bytes"] == "15000000"
    assert r.data["sample_count"] == "3"
    assert r.data["download_mbps_min"] == "850.00"
    assert r.data["upload_mbps_max"] == "100.00"
    assert download.call_count == 3
    assert upload.call_count == 3
    assert r.data["isp_label"] == "Gigaclear"
    assert r.data["expected_speed_mbps"] == "300.0"
    assert r.data["tolerance_percent"] == "10.0"
    assert r.data["acceptable_min_mbps"] == "270.00"
    assert r.data["acceptable_max_mbps"] == "330.00"
    assert mod._tile_len(r.data["note_row1"]) <= 15
