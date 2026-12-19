"""Collector-owned live session and notification rules, independent of viewers."""

import math
import queue
import sqlite3
import sys
import threading
import time
from contextlib import closing

import history
import sources


def valid(value, low=0, high=100):
    return type(value) in (float, int) and math.isfinite(value) and low <= value <= high


def difference(gpu):
    edge, hot = gpu.get("temp"), gpu.get("hotspot")
    if valid(edge, 0, 150) and valid(hot, edge, 150):
        return hot - edge


class Health:
    def __init__(self, cfg, start=None):
        self.cfg = cfg
        self.options = cfg.get("health", {})
        self.rules = {}
        for label, rule in cfg.get("temperatures", {}).items():
            if not isinstance(rule, dict) or not all(
                valid(rule.get(k), 0, 150) for k in ("warning", "critical")
            ):
                print(
                    f"[health] Invalid temperature limits for {label}, rule skipped",
                    file=sys.stderr,
                )
                continue
            self.rules[label] = {
                "duration": 20,
                "hysteresis": 4,
                "cooldown": 300,
                **rule,
            }
        self.file = history.path()
        self.lock = threading.RLock()
        self.jobs = queue.Queue(256)
        self.start = start if start is not None else time.time()
        self.peaks = {}
        self.last = self.tick = None
        self.current = {}
        self.pending = {}
        self.active = {}
        self.cooldowns = {}
        self.drives = {}
        self.unread = []
        self.database = "starting"
        self.lost = 0
        self.journal = "starting" if self.options.get("journal") else "disabled"
        self.smart = "starting"

    def enqueue(self, *job):
        try:
            self.jobs.put_nowait(job)
        except queue.Full:
            self.lost += 1

    def reset(self):
        with self.lock:
            self.start = time.time()
            self.peaks.clear()

    def status(self):
        with self.lock:
            return dict(
                start=self.start,
                peaks=self.peaks.copy(),
                current=self.current,
                last=self.last,
                active=list(self.active.values()),
                unread=self.unread,
                database=self.database,
                lost=self.lost,
                smart=self.smart,
                drives=self.drives,
                journal=self.journal,
            )

    def held(self, key, condition, now, delay):
        if not condition:
            self.pending.pop(key, None)
            return False
        return now - self.pending.setdefault(key, now) >= delay

    def fault(self, key, label, level, ts, summary, suggestion, now=0, cooldown=0):
        old = self.active.get(key)
        if not level:
            self.active.pop(key, None)
            return
        if old and (level == old["severity"] or old["severity"] == "critical"):
            return
        source, device = key
        self.active[key] = dict(
            label=label, severity=level, summary=summary, suggestion=suggestion
        )
        if level == "critical" or now >= self.cooldowns.get(key, 0):
            self.enqueue("event", ts, source, device, label, summary, level, suggestion)
            self.cooldowns[key] = now + cooldown

    def temperature(self, label, value, rule, ts, now):
        key = ("Temperature", label)
        critical = value is not None and value >= rule["critical"]
        warn = self.held(
            key, value is not None and value >= rule["warning"], now, rule["duration"]
        )
        if (
            value is not None
            and key in self.active
            and value >= rule["warning"] - rule["hysteresis"]
        ):
            warn = True
        self.fault(
            key,
            label,
            "critical" if critical else "warning" if warn else None,
            ts,
            "Critical temperature" if critical else "High temperature",
            "Inspect airflow, cooling and recent load.",
            now,
            rule["cooldown"],
        )

    def observe(self, row, now, wall):
        ts = row["ts"]
        with self.lock:
            # A real clock correction moves the sampler's wall clock too.
            # Older payloads alone (or a replayed monotonic tick) are stale.
            if (
                self.last is not None
                and self.last - ts > 5
                and abs(wall - ts) < 1
                and now > self.tick
            ):
                self.last = self.tick = None
                self.start = min(self.start, ts)
            if abs(wall - ts) > 5 or (self.last is not None and ts <= self.last):
                self.pending.clear()
                return
            interval = self.cfg.get("server", {}).get("interval", 1)
            elapsed = now - self.tick if self.tick is not None else 0
            if self.last is None or max(elapsed, ts - self.last) > interval * 2.5:
                self.pending.clear()
                elapsed = 0
            self.tick, self.last = now, ts
            for device, d in list(self.drives.items()):
                if d["status"] in ("current", "partial") and wall - d[
                    "updated"
                ] > self.options.get("smart_stale", 7200):
                    self.drives = {**self.drives, device: dict(d, status="stale")}
                    self.smart = "partial"
            cpu, gpu = row["cpu"], row["gpu"]
            cl, gl = cpu.get("usage"), gpu.get("usage")
            cl, gl = cl if valid(cl) else None, gl if valid(gl) else None
            delta = difference(gpu)
            metrics = [
                ("load", "CPU", cl, None),
                ("load", "GPU", gl, None),
                ("delta", "GPU", delta, gl),
            ]
            for device, source, load in (("CPU", cpu, cl), ("GPU", gpu, gl)):
                watts = source.get("power")
                metrics.append(
                    ("watts", device, watts if valid(watts, 0, 2000) else None, load)
                )
            for metric, field in (("rpm", "fan_rpm"), ("clock", "memory_clock")):
                v = gpu.get(field)
                metrics.append((metric, "GPU", v if valid(v, 0, 50000) else None, gl))
            temps = [
                ("CPU", cpu.get("temp"), cl),
                ("GPU", gpu.get("temp"), gl),
                ("Hotspot", gpu.get("hotspot"), gl),
                ("VRAM", gpu.get("mem_temp"), gl),
                ("Board", row.get("mobo_temp"), cl),
            ]
            drives = {d["label"]: d.get("temp") for d in row.get("drives", [])}
            temps.extend(
                (d["label"], drives.get(d["label"]), cl)
                for d in self.cfg.get("drives", [])
            )
            for label, value, load in temps:
                value = value if valid(value, -30, 150) else None
                metrics.append(("temp", label, value, load))
                if (
                    value is not None
                    and ts >= self.start
                    and (label not in self.peaks or value > self.peaks[label]["value"])
                ):
                    self.peaks[label] = dict(value=value, ts=ts, load=load)
                rules = self.rules
                rule = rules.get(label, rules.get("Drive"))
                if rule:
                    self.temperature(label, value, rule, ts, now)
            fans = row.get("fans", {})
            mapping = self.cfg.get("fans", {})
            for channel in sorted(mapping.keys() | fans.keys()):
                rule = mapping.get(channel, {})
                label = rule.get("label", channel)
                rpm = fans.get(channel)
                rpm = rpm if valid(rpm, 0, 50000) else None
                metrics.append(("rpm", label, rpm, cl))
                expected = rule.get("expected") == "always" or (
                    rule.get("expected") == "warm"
                    and valid(cpu.get("temp"), rule.get("above", 60), 150)
                )
                key = "Fan", channel
                stopped = self.held(
                    key,
                    expected and rpm is not None and rpm < rule.get("minimum", 300),
                    now,
                    rule.get("grace", 20),
                )
                self.fault(
                    key,
                    label,
                    "warning" if stopped else None,
                    ts,
                    "Low fan speed",
                    "Verify header mapping, fan curve and rotation.",
                    now,
                    rule.get("cooldown", 300),
                )
            opt = self.options
            loaded = self.held(
                "loaded",
                delta is not None
                and gl is not None
                and gl >= opt.get("loaded_gpu", 80),
                now,
                opt.get("loaded_dwell", 30),
            )
            metrics.append(("loaded", "GPU", delta if loaded else None, gl))
            idle = self.held(
                "idle",
                valid(gl, 0, opt.get("idle_gpu", 10))
                and valid(cl, 0, opt.get("idle_cpu", 15))
                and valid(gpu.get("power"), 0.01, 2000),
                now,
                opt.get("idle_dwell", 30),
            )
            self.current = {m + " " + d: v for m, d, v, l in metrics}
            self.enqueue("sample", ts, metrics, elapsed if idle else 0)
            warm = [
                v["label"]
                for (source, _), v in self.active.items()
                if source == "Temperature" and v["severity"] == "warning"
            ]
            urgent = [
                v["label"]
                for (source, _), v in self.active.items()
                if source != "Temperature" or v["severity"] == "critical"
            ]
            alerts = list(dict.fromkeys(urgent + self.unread + warm))
            if alerts:
                row["warm_notice"] = not (urgent or self.unread)
                row["notice"] = alerts[0][:11] + (
                    f" +{len(alerts) - 1}" if len(alerts) > 1 else ""
                )
            elif self.database == "unavailable":
                row["notice"] = "History ?"
            elif self.journal in ("unavailable", "kernel access unverified"):
                row["notice"] = "Journal ?"
            elif self.smart in ("partial", "unavailable"):
                row["notice"] = "SMART ?"

    def update_smart(self, records):
        with self.lock:
            self.drives = records
            expected = {d["label"] for d in self.cfg.get("drives", [])}
            self.smart = (
                "current"
                if expected <= {r["label"] for r in records.values()}
                and all(d["status"] == "current" for d in records.values())
                else "partial"
            )
            for device, d in records.items():
                if d["status"] not in ("current", "partial"):
                    continue
                data = d["data"]
                bad = data.get("critical") or data.get("failing") or data.get("failed")
                self.fault(
                    ("SMART", device),
                    d["label"],
                    "critical" if bad else None,
                    d["updated"],
                    "Active SMART warning",
                    "Verify backups and inspect drive health.",
                )
                # A failed attributes call must not erase the last usable baseline.
                if d["status"] == "current":
                    self.enqueue("smart", device, d["label"], d["updated"], data)
            for key in list(self.active):
                if key[0] == "SMART" and key[1] not in records:
                    self.active.pop(key)

    def poll_smart(self):
        while True:
            try:
                self.update_smart(sources.smart(self.cfg))
            except Exception:
                with self.lock:
                    self.smart = "unavailable"
                    self.drives = {
                        k: dict(v, status="unavailable") for k, v in self.drives.items()
                    }
            time.sleep(max(60, self.options.get("smart_interval", 300)))

    def poll_journal(self):
        while True:
            try:
                visible = sources.kernel_visible()
                for record in sources.journal():
                    self.journal = (
                        "following permitted entries"
                        if visible
                        else "kernel access unverified"
                    )
                    if record:
                        ts, label, msg, hint = record
                        # Only the optional follower can wait for queue space.
                        self.jobs.put(
                            ("event", ts, "Journal", label, label, msg, "warning", hint)
                        )
            except Exception:
                pass
            self.journal = "unavailable"
            time.sleep(60)

    def writer(self):
        # Unexpected integration errors must not leave a dead writer reporting current.
        while True:
            try:
                self._write_batches()
            except Exception as exc:
                self.database = "unavailable"
                self.lost += 1
                print(
                    f"[health] Restarting history writer ({type(exc).__name__})",
                    file=sys.stderr,
                )
                time.sleep(10)

    def _write_batches(self):
        db = None
        # Boot time includes suspend, but ignores wall-clock adjustments.
        wall_origin = time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)
        batch = history.Batch()
        pending = []
        deadline = 0
        first_sample = True
        while True:
            job = self.jobs.get()
            kind, *args = job
            if kind == "sample":
                batch.add(*args)
                if not first_sample and time.monotonic() < deadline:
                    continue
                first_sample = False
            elif kind in ("event", "smart"):
                pending.append(job)
                # Coalesce bursts into one transaction without delaying the sampler.
                until = time.monotonic() + 0.2
                for _ in range(255):
                    try:
                        extra = self.jobs.get(timeout=max(0, until - time.monotonic()))
                    except queue.Empty:
                        break
                    if extra[0] == "sample":
                        batch.add(*extra[1:])
                    elif extra[0] in ("event", "smart"):
                        pending.append(extra)
            try:
                if db is None:
                    db = history.connect(self.file)
                with db:
                    batch.save(db)
                    for kind, *args in pending:
                        if kind == "event":
                            history.incident(db, *args)
                        else:
                            history.snapshot(db, *args)
                    safe_now = wall_origin + time.clock_gettime(time.CLOCK_BOOTTIME)
                    history.compact(db, min(time.time(), safe_now))
                pending.clear()
                batch = history.Batch()
                self.database = "current"
                deadline = time.monotonic() + 60
                self.unread = history.unacknowledged(db)
            except (OSError, sqlite3.Error):
                self.database = "unavailable"
                if db is not None:
                    db.close()
                    db = None
                deadline = time.monotonic() + 10
                if len(batch.rows) > 5000 or len(pending) > 256:
                    batch = history.Batch()
                    pending.clear()
                    self.lost += 1

    def launch(self):
        for task in (self.writer, self.poll_smart, self.poll_journal):
            if task == self.poll_journal and not self.options.get("journal"):
                continue
            threading.Thread(target=task, daemon=True).start()

    def query(self, route, q):
        if route == "status":
            return self.status()
        with closing(history.connect(self.file, True)) as db:
            db.execute("BEGIN")
            if route == "events":
                return [
                    dict(r)
                    for r in db.execute(
                        """SELECT id,label,source,summary,severity,
                    suggestion,first,last,count,ack FROM events WHERE (last,id)<(?,?) AND (?='' OR severity=?)
                    AND (?='' OR label=?) ORDER BY last DESC,id DESC LIMIT 100""",
                        (
                            float(q.get("until", 2**40)),
                            int(q.get("before", 2**63 - 1)),
                            q.get("severity", ""),
                            q.get("severity", ""),
                            q.get("device", ""),
                            q.get("device", ""),
                        ),
                    )
                ]
            start, end = int(q["start"]), int(q["end"])
            if not (0 <= start < end <= 2**40 and end - start <= 731 * history.DAY):
                raise ValueError
            if route == "trends":
                return history.trends(
                    db,
                    start,
                    end,
                    q.get("metric", ""),
                    q.get("device", ""),
                    int(q.get("band", -1)),
                )
            if route == "storage":
                return history.storage(db, start, end)
            raise ValueError

    def acknowledge(self, event_id):
        with closing(history.connect(self.file)) as db, db:
            if not db.execute(
                "UPDATE events SET ack=? WHERE id=?", (time.time(), event_id)
            ).rowcount:
                raise ValueError("Unknown event")
        self.enqueue("refresh")
