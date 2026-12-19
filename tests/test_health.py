import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import collector
import history
import sources
from health import Health, difference
from native_pulse.model import Pulse


class Rules(unittest.TestCase):
    def setUp(self):
        self.h = Health(collector.load_config(), 0)

    def sample(self, t, temp=50, load=2, rpm=0, watts=33, age=0):
        r = dict(
            ts=t,
            cpu=dict(temp=temp, usage=5),
            gpu=dict(temp=65, hotspot=85, power=watts, usage=load, fan_rpm=0),
            fans={"fan2": rpm, "fan1": 0},
            drives=[dict(label="SPCC", temp=45)],
        )
        self.h.observe(r, t, t + age)
        return r

    def test_paired_and_idle(self):
        self.assertEqual(difference(dict(temp=65, hotspot=85)), 20)
        for v in (None, 64, float("nan")):
            self.assertIsNone(difference(dict(temp=65, hotspot=v)))
        for t in range(32):
            self.sample(t)
            self.assertEqual(self.h.jobs.get()[-1], int(t >= 30))
        for t, load, watts in (
            (32, 90, 120),
            (33, 0, 33),
            (34, 0, None),
            (35, None, 30),
        ):
            self.sample(t, load=load, watts=watts)
            self.assertFalse(self.h.jobs.get()[-1])
            self.assertIsNone(self.h.current["loaded GPU"])
        self.assertFalse(self.h.active)

    def test_session_reset_replay_and_stale(self):
        self.sample(1, 74)
        self.sample(2)
        self.sample(3, 90, age=6)
        self.assertEqual(self.h.peaks["CPU"], dict(value=74, load=5, ts=1))
        self.assertEqual(self.h.peaks["SPCC"]["value"], 45)
        with patch("health.time.time", return_value=3):
            self.h.reset()
        self.sample(1, 90)
        self.assertEqual(self.h.peaks, {})
        self.assertFalse(self.h.active)

    def test_heat_spike_gap_recovery_cooldown_and_critical(self):
        self.sample(1, 81)
        self.sample(2, 60)
        self.sample(3, 81)
        self.sample(55, 81)
        self.assertFalse(self.h.active)
        for t in range(56, 71):
            self.sample(t, 81)
        self.assertIn("CPU", self.sample(71, 79)["notice"])
        self.sample(72, 75)
        self.assertFalse(self.h.active)
        for t in range(73, 90):
            self.sample(t, 81)
        self.assertEqual(len([j for j in self.h.jobs.queue if j[0] == "event"]), 1)
        self.sample(90, 90)
        self.assertEqual(self.h.active["Temperature", "CPU"]["severity"], "critical")

    def test_confirmed_fans_only(self):
        for t in range(25):
            self.sample(t)
        self.assertFalse(self.h.active)
        self.h.cfg["fans"]["fan2"].update(expected="always", grace=2)
        self.sample(25)
        self.sample(26, rpm=None)
        self.sample(27)
        self.sample(99)
        self.sample(100)
        self.assertFalse(self.h.active)
        row = self.sample(101)
        p = Pulse()
        self.assertTrue(p.record(row))
        self.assertEqual(p.data["notice"], "fan2")
        self.assertFalse(p.record(row))
        self.sample(102, rpm=500)
        self.assertFalse(self.h.active)

    def test_optional_sources_fail_independently(self):
        for poll, source, state in (
            (self.h.poll_smart, "smart", "smart"),
            (self.h.poll_journal, "journal", "journal"),
        ):
            with (
                patch("sources.kernel_visible", return_value=True),
                patch("sources." + source, side_effect=PermissionError),
                patch("health.time.sleep", side_effect=StopIteration),
            ):
                with self.assertRaises(StopIteration):
                    poll()
            self.assertEqual(self.h.status()[state], "unavailable")
        self.sample(40)
        self.assertEqual(self.h.current["temp CPU"], 50)

    def test_storage_errors_do_not_block_sampler(self):
        for failure in (
            "database is locked",
            "disk is full",
            "attempt to write a readonly database",
        ):
            self.sample((self.h.last or 0) + 1)
            job = self.h.jobs.get()
            with (
                patch.object(self.h.jobs, "get", side_effect=[job, StopIteration]),
                patch("history.connect", side_effect=sqlite3.OperationalError(failure)),
            ):
                with self.assertRaises(StopIteration):
                    self.h._write_batches()
            self.assertEqual(self.h.database, "unavailable")
            self.assertEqual(self.h.current["temp CPU"], 50)

    def test_clock_step_is_a_gap_without_replaying_samples(self):
        self.sample(1000, 81)
        self.h.observe({"ts": 400, "cpu": {"temp": 82}, "gpu": {}}, 1001, 400)
        self.assertEqual(self.h.last, 400)
        self.assertEqual(self.h.jobs.qsize(), 2)
        self.assertEqual(self.h.pending[("Temperature", "CPU")], 1001)
        self.h.observe({"ts": 300, "cpu": {"temp": 89}, "gpu": {}}, 1002, 401)
        self.assertEqual(self.h.last, 400)

    def test_journal(self):
        for m in (
            "[UFW BLOCK] IN=eno1 GPU reset required",
            "MCE: Machine Check Exception support enabled",
            "amdgpu: GPU reset capabilities",
            "EDAC MC0: Giving out device",
        ):
            self.assertIsNone(sources.classify(dict(MESSAGE=m, _TRANSPORT="kernel")), m)
        for m in (
            "mce: Machine check events logged",
            "EDAC MC0: 1 UE memory",
            "amdgpu: GPU reset begin!",
            "I/O error, dev sda, sector 31",
        ):
            self.assertIsNotNone(sources.classify(dict(MESSAGE=m, _TRANSPORT="kernel")))
        event = sources.classify(
            dict(MESSAGE="Device: /dev/sdb failed SMART secret", _COMM="smartd")
        )
        self.assertNotIn("secret", str(event))

    def test_smart_stale_unsupported_first_critical_and_privacy(self):
        props = {
            sources.NVME: dict(SmartUpdated=20, SmartCriticalWarning=["reliability"])
        }
        self.assertEqual(sources.smart_record(props, {}, 100, 60)["status"], "stale")
        self.assertEqual(sources.smart_record({}, {}, 100, 60)["status"], "unsupported")
        d = sources.smart_record(
            props, dict(media_errors=0, num_err_log_entries=9862), 21, 60
        )
        d["label"] = "970 EVO Plus"
        self.h.update_smart({sources.identity("970", "sensitive"): d})
        self.assertNotIn("sensitive", json.dumps(self.h.status()))
        self.assertTrue(self.h.active)


class Database(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "metrics.db"
        self.db = history.connect(self.file)
        self.addCleanup(self.db.close)

    def test_all_tiers_gaps_weighted_peaks_and_restart(self):
        t = history.DAY * 100
        batch = history.Batch()
        for dt, temp, watts in (
            (0, 40, 30),
            (1, 90, 32),
            (60, 50, 33),
            (120, 60, 32),
            (3600, 35, 34),
        ):
            batch.add(
                t + dt,
                [("temp", "CPU", temp, 81 + dt % 2), ("watts", "GPU", watts, 4)],
                1,
            )
        batch.save(self.db)
        history.snapshot(self.db, "a", "disk", t, {"media_errors": 0})
        history.incident(
            self.db, t, "Journal", "GPU", "GPU", "Reset", "warning", "Check logs"
        )
        self.db.commit()
        self.db.close()
        db = history.connect(self.file)
        self.addCleanup(db.close)
        for days, step in ((0, 60), (7, 900), (90, 3600)):
            with db:
                history.compact(db, t + history.DAY * days + 3600)
            rows = history.trends(db, t, t + 7200, "temp", "CPU", 80)
            spike = max(rows["rows"], key=lambda r: r["high"])
            self.assertEqual(
                (spike["peak"], spike["load"], spike["resolution"]), (t + 1, 82, step)
            )
            self.assertEqual(sum(r["n"] for r in rows["rows"]), 5)
            self.assertEqual(rows["idle"], dict(seconds=5, median=32))
            if days:
                self.assertEqual(spike["mean"], 60)
                self.assertEqual(len(rows["rows"]), 2)
                self.assertLess(rows["rows"][1]["resolution"], step)
        history.compact(db, t + 731 * history.DAY)
        for name, n in (("idle", 0), ("telemetry", 0), ("events", 1), ("smart", 1)):
            self.assertEqual(
                db.execute(f"SELECT count(*) FROM {name}").fetchone()[0], n
            )

    def test_group_ack_and_recurrence(self):
        h = Health({}, 0)
        h.file = self.file
        for t in (1, 2, 3):
            with self.db:
                history.incident(
                    self.db,
                    t,
                    "Journal",
                    "GPU",
                    "GPU",
                    "Reset",
                    "warning",
                    "Check logs",
                )
            if t == 2:
                h.acknowledge(1)
                self.assertTrue(h.query("events", {})[0]["ack"])
        (event,) = h.query("events", {})
        self.assertIsNone(event["ack"])
        self.assertEqual(event["count"], 3)

    def test_baseline_replacement_reset(self):
        for device, day, count in (
            ("a", 1, 9862),
            ("a", 2, 9863),
            ("b", 2, 50),
            ("a", 3, 1),
        ):
            history.snapshot(
                self.db,
                device,
                "970",
                day * history.DAY,
                dict(num_err_log_entries=count, media_errors=0),
            )
        changes = history.storage(self.db, 0, 4 * history.DAY)
        self.assertIn("num_err_log_entries", changes["a"]["reset"])
        self.assertFalse(changes["b"]["changes"])
        self.assertEqual(
            [r[0] for r in self.db.execute("SELECT severity FROM events")],
            ["info", "info"],
        )

    def test_read_only_and_bounds(self):
        h = Health({}, 0)
        h.file = self.file
        with self.assertRaises(ValueError):
            h.query("trends", dict(start=1, end=800 * history.DAY))
        db = history.connect(self.file, True)
        with self.assertRaises(sqlite3.OperationalError):
            db.execute("DELETE FROM telemetry")
        db.close()

    def test_smart_ack_survives_cache_replay(self):
        h = Health({}, 0)
        h.file = self.file
        event = (
            100,
            "SMART",
            "drive",
            "disk",
            "Active SMART warning",
            "critical",
            "Check backups",
        )
        with self.db:
            history.incident(self.db, *event)
        h.acknowledge(1)
        with self.db:
            history.incident(self.db, *event)
        (group,) = h.query("events", {})
        self.assertEqual(group["count"], 1)
        self.assertIsNotNone(group["ack"])

    def test_counter_reset_inside_one_day_and_missing_endpoint(self):
        for ts, value in [(1, 100), (86401, 2), (86402, 200)]:
            history.snapshot(self.db, "disk", "970", ts, {"total_data_written": value})
        row = history.storage(self.db, 0, 90000)["disk"]
        self.assertIn("total_data_written", row["reset"])
        self.assertEqual(row["changes"], {})
        history.snapshot(self.db, "disk", "970", 172801, {"total_data_written": 220})
        history.snapshot(self.db, "disk", "970", 259201, {"media_errors": 0})
        self.assertEqual(history.storage(self.db, 86400, 300000)["disk"]["changes"], {})

    def test_warnings_clear_on_recovery_critical_and_fan_latch(self):
        h = Health(collector.load_config(), 0)
        for t in range(17):
            row = dict(ts=t, cpu=dict(temp=81), gpu={})
            h.observe(row, t, t)
        self.assertTrue(row["warm_notice"])
        for job in h.jobs.queue:
            if job[0] == "event":
                history.incident(self.db, *job[1:])
        self.assertEqual(history.unacknowledged(self.db), [])
        row = dict(ts=17, cpu=dict(temp=60), gpu={})
        h.observe(row, 17, 17)
        self.assertNotIn("notice", row)
        history.incident(
            self.db,
            18,
            "Temperature",
            "CPU",
            "CPU",
            "High temperature",
            "critical",
            "Inspect cooling",
        )
        history.incident(
            self.db, 19, "Fan", "fan2", "fan2", "Low RPM", "warning", "Inspect fan"
        )
        self.assertEqual(history.unacknowledged(self.db), ["fan2", "CPU"])
