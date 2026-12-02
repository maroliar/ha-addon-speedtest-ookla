"""Run with: python -m unittest discover -s tests   (from the add-on folder).

paho-mqtt is not needed: main.py is imported with a stub in its place.
"""
import json
import subprocess
import sys
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if "paho" not in sys.modules:  # stub, only for importing main.py
    paho = types.ModuleType("paho"); paho.mqtt = types.ModuleType("paho.mqtt")
    paho.mqtt.client = types.ModuleType("paho.mqtt.client")
    sys.modules.update({"paho": paho, "paho.mqtt": paho.mqtt, "paho.mqtt.client": paho.mqtt.client})

import main  # noqa: E402
import ookla  # noqa: E402
from main import entity_configs, next_slot  # noqa: E402

RAW_TEXT = (ROOT / "tests/fixtures/result.json").read_text()
RAW = json.loads(RAW_TEXT)


class ParseResult(unittest.TestCase):
    def test_result(self):
        r = ookla.parse_result(RAW)
        self.assertEqual(r.download_mbps, 943.3)   # 117912345 B/s * 8
        self.assertEqual(r.upload_mbps, 104.81)
        self.assertEqual(r.ping_ms, 8.7)
        self.assertEqual(r.jitter_ms, 0.4)
        self.assertEqual(r.packet_loss_pct, 0.0)
        self.assertEqual(r.isp, "Virgin Media Ireland")
        self.assertEqual(r.server_id, 58482)
        self.assertEqual(r.server_name, "eir - Dublin")
        self.assertTrue(r.result_url.startswith("https://www.speedtest.net/result/"))

    def test_packet_loss_missing(self):
        raw = dict(RAW); raw.pop("packetLoss")
        self.assertIsNone(ookla.parse_result(raw).packet_loss_pct)

    def test_not_a_result(self):
        with self.assertRaises(ookla.SpeedtestError):
            ookla.parse_result({"type": "log", "message": "x"})


def _proc(code, out="", err=""):
    return subprocess.CompletedProcess([], code, out, err)


class RunCli(unittest.TestCase):
    def test_ok_with_log_lines_before(self):
        out = '{"type":"testStart"}\n' + RAW_TEXT
        with mock.patch("ookla.subprocess.run", return_value=_proc(0, out)) as run:
            r = ookla.run(58482)
        self.assertEqual(r.server_id, 58482)
        self.assertIn("--server-id=58482", run.call_args.args[0])
        self.assertIn("--accept-license", run.call_args.args[0])

    def test_cli_error_message(self):
        err = '{"type":"log","level":"error","message":"No servers defined (NoServersException)"}'
        with mock.patch("ookla.subprocess.run", return_value=_proc(2, "", err)):
            with self.assertRaisesRegex(ookla.SpeedtestError, "NoServersException"):
                ookla.run(1)

    def test_timeout(self):
        with mock.patch("ookla.subprocess.run", side_effect=subprocess.TimeoutExpired("speedtest", 150)):
            with self.assertRaisesRegex(ookla.SpeedtestError, "no answer"):
                ookla.run(1)

    def test_falls_back_to_next_server(self):
        answers = [_proc(2, "", '{"type":"log","level":"error","message":"down"}'), _proc(0, RAW_TEXT)]
        with mock.patch("ookla.subprocess.run", side_effect=answers) as run:
            r = ookla.run_first_working([111, 58482], log=lambda m: None)
        self.assertEqual(r.server_id, 58482)
        self.assertEqual(run.call_count, 2)

    def test_all_servers_fail(self):
        with mock.patch("ookla.subprocess.run", return_value=_proc(2, "", "boom")):
            with self.assertRaisesRegex(ookla.SpeedtestError, "all servers failed"):
                ookla.run_first_working([1, 2], log=lambda m: None)


class Schedule(unittest.TestCase):
    def test_hourly_at_five_past(self):
        self.assertEqual(next_slot(datetime(2026, 12, 2, 13, 4, 59), 60, 5), datetime(2026, 12, 2, 13, 5))
        self.assertEqual(next_slot(datetime(2026, 12, 2, 13, 5, 0), 60, 5), datetime(2026, 12, 2, 14, 5))
        self.assertEqual(next_slot(datetime(2026, 12, 2, 23, 30), 60, 5), datetime(2026, 12, 3, 0, 5))

    def test_grid_restarts_at_midnight(self):
        # 100-minute grid: last slot of the day is 23:25, then 00:05 (not 01:05)
        self.assertEqual(next_slot(datetime(2026, 12, 2, 23, 30), 100, 5), datetime(2026, 12, 3, 0, 5))


class Discovery(unittest.TestCase):
    def test_entities(self):
        ids = {f"{c}.{o}" for c, o, _ in entity_configs()}
        self.assertIn("sensor.speedtest_ookla_download", ids)
        self.assertIn("button.speedtest_ookla_run", ids)
        for comp, obj, cfg in entity_configs():
            self.assertEqual(cfg["unique_id"], obj)
            self.assertEqual(cfg["default_entity_id"], f"{comp}.{obj}")


class RestoreRetained(unittest.TestCase):
    def _addon(self):
        a = main.Addon.__new__(main.Addon)  # no MQTT connection
        a.last_state = a.last_attrs = None
        return a

    def test_restores_only_when_empty(self):
        a = self._addon()
        a._restore(main.STATE_TOPIC, b'{"download": 900.1, "status": "ok"}')
        a._restore(main.ATTRS_TOPIC, b'{"server_id": 58482}')
        self.assertEqual(a.last_state["download"], 900.1)
        self.assertEqual(a.last_attrs["server_id"], 58482)
        a._restore(main.STATE_TOPIC, b'{"download": 1.0}')  # echo of a later publish: ignored
        self.assertEqual(a.last_state["download"], 900.1)

    def test_ignores_garbage(self):
        a = self._addon()
        a._restore(main.STATE_TOPIC, b"not json")
        a._restore(main.STATE_TOPIC, b"[1, 2]")
        self.assertIsNone(a.last_state)


if __name__ == "__main__":
    unittest.main()
