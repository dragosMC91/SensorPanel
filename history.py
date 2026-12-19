"""Private SQLite history. Each UTC bucket lives at exactly one resolution."""

import json
import os
import sqlite3
from collections import Counter
from pathlib import Path

DAY = 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS telemetry(
 step INTEGER, t INTEGER, metric TEXT, device TEXT, band INTEGER,
 n INTEGER, total REAL, low REAL, high REAL, peak REAL, load REAL,
 PRIMARY KEY(step,t,metric,device,band)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS idle(
 step INTEGER,t INTEGER, watts REAL, seconds REAL,
 PRIMARY KEY(step,t,watts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS smart(
 device TEXT, day INTEGER, label TEXT, updated INTEGER, data TEXT,
 PRIMARY KEY(device,day)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY, source TEXT, device TEXT, label TEXT, summary TEXT,
 severity TEXT, suggestion TEXT, first REAL, last REAL, count INTEGER, ack REAL);
CREATE INDEX IF NOT EXISTS groups_idx ON events(source,device,summary,last);
"""
# Test the old maximum before replacing it. SQLite evaluates all RHSs first.
MERGE = """
 ON CONFLICT DO UPDATE SET n=n+excluded.n, total=total+excluded.total,
 low=min(low,excluded.low), high=max(high,excluded.high),
 peak=CASE WHEN excluded.high>high THEN excluded.peak ELSE peak END,
 load=CASE WHEN excluded.high>high THEN excluded.load ELSE load END
"""
IDLE_MERGE = " ON CONFLICT DO UPDATE SET seconds=seconds+excluded.seconds"


def path():
    root = os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state"
    return (
        Path(root) if Path(root).is_absolute() else Path.home() / ".local/state"
    ) / "sensor-panel/metrics.db"


def connect(file, readonly=False):
    if readonly:
        db = sqlite3.connect(file.as_uri() + "?mode=ro", uri=True, timeout=0.3)
    else:
        file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        db = sqlite3.connect(file, timeout=0.3)
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
    db.row_factory = sqlite3.Row
    return db


def compact(db, now):
    # Move only complete parent intervals. Insert and delete share a transaction.
    for step, parent, days in ((60, 900, 7), (900, 3600, 90), (3600, None, 730)):
        end = (int(now) - days * DAY) // (parent or step) * (parent or step)
        args = step, end
        if parent:
            db.execute(
                f"""INSERT INTO telemetry
                SELECT {parent},t/{parent}*{parent},metric,device,band,n,total,low,high,peak,load
                FROM telemetry WHERE step=? AND t<?"""
                + MERGE,
                args,
            )
            db.execute(
                f"""INSERT INTO idle
                SELECT {parent},t/{parent}*{parent},watts,seconds FROM idle
                WHERE step=? AND t<?"""
                + IDLE_MERGE,
                args,
            )
        for table in ("telemetry", "idle"):
            db.execute(f"DELETE FROM {table} WHERE step=? AND t<?", args)


class Batch:
    def __init__(self):
        self.rows = {}
        self.idle = Counter()

    def add(self, ts, metrics, idle_seconds):
        minute = int(ts) // 60 * 60
        for metric, device, value, load in metrics:
            if value is None:
                continue
            bands = [-1]
            if load is not None and metric in ("temp", "delta", "rpm", "loaded"):
                bands.append(min(90, int(load) // 10 * 10))
            for band in bands:
                key = (60, minute, metric, device, band)
                row = self.rows.setdefault(key, [0, 0, value, value, ts, load])
                row[0] += 1
                row[1] += value
                row[2] = min(row[2], value)
                if value > row[3]:
                    row[3:] = value, ts, load
            if idle_seconds and metric == "watts" and device == "GPU":
                self.idle[60, minute, value] += idle_seconds

    def save(self, db):
        db.executemany(
            "INSERT INTO telemetry VALUES(?,?,?,?,?,?,?,?,?,?,?)" + MERGE,
            ((*key, *values) for key, values in self.rows.items()),
        )
        db.executemany(
            "INSERT INTO idle VALUES(?,?,?,?)" + IDLE_MERGE,
            ((*key, value) for key, value in self.idle.items()),
        )


def incident(db, ts, source, device, label, summary, severity, suggestion):
    group = source, device, summary
    row = db.execute(
        """SELECT id,last FROM events WHERE source=? AND device=? AND summary=?
        AND last>=? ORDER BY last DESC LIMIT 1""",
        (*group, ts - 3600),
    ).fetchone()
    # Reopening the collector can return the very same cached SMART warning.
    if row and source == "SMART" and ts <= row["last"]:
        return
    if row:
        db.execute(
            """UPDATE events SET last=max(last,?),count=count+1,ack=NULL,
                   severity=CASE WHEN severity='critical' THEN severity ELSE ? END WHERE id=?""",
            (ts, severity, row[0]),
        )
    else:
        db.execute(
            """INSERT INTO events VALUES(NULL,?,?,?,?,?,?,?,?,1,NULL)""",
            (source, device, label, summary, severity, suggestion, ts, ts),
        )


def unacknowledged(db):
    """Ordinary heat warnings clear from the panel on recovery only."""
    return [
        r[0]
        for r in db.execute("""SELECT label FROM events
        WHERE ack IS NULL AND severity!='info'
        AND (source!='Temperature' OR severity='critical')
        GROUP BY label ORDER BY max(last) DESC LIMIT 50""")
    ]


def snapshot(db, device, label, updated, data):
    old = db.execute(
        "SELECT updated,data FROM smart WHERE device=? ORDER BY day DESC LIMIT 1",
        (device,),
    ).fetchone()
    if old and updated <= old[0]:
        return
    prev = json.loads(old[1]) if old else {}
    resets = prev.get("_resets", {}) if old and old[0] // DAY == updated // DAY else {}
    for key in (
        "media_errors",
        "num_err_log_entries",
        "unsafe_shutdowns",
        "total_data_written",
        "bad_sectors",
    ):
        if key not in data or key not in prev or data[key] == prev[key]:
            continue
        reset = data[key] < prev[key]
        if reset:
            resets[key] = updated
        elif key == "total_data_written":
            continue
        summary = key.replace("_", " ") + (" reset" if reset else " increased")
        severity = (
            "warning"
            if not reset and key in ("bad_sectors", "media_errors")
            else "info"
        )
        incident(
            db,
            updated,
            "SMART",
            device,
            label,
            summary,
            severity,
            "Check backups and inspect drive error details.",
        )
    if resets:
        data = dict(data, _resets=resets)
    db.execute(
        "INSERT OR REPLACE INTO smart VALUES(?,?,?,?,?)",
        (device, updated // DAY, label, updated, json.dumps(data)),
    )


def histogram(db, start, end):
    rows = db.execute(
        """SELECT watts,sum(seconds) FROM idle WHERE step IN (60,900,3600) AND t>=? AND t<?
                         GROUP BY watts ORDER BY watts""",
        (start, end),
    ).fetchall()
    seconds = sum(s for w, s in rows)
    partial = 0
    for i, (watts, s) in enumerate(rows):
        partial += s
        if partial >= seconds / 2:
            if partial == seconds / 2 and i + 1 < len(rows):
                watts = (watts + rows[i + 1][0]) / 2
            return dict(seconds=seconds, median=watts)
    return dict(seconds=0, median=None)


def trends(db, start, end, metric="", device="", band=-1):
    if band not in (-1, *range(0, 100, 10)):
        raise ValueError
    # Limit the response even for a two-year request. Preserve the actual spike
    # and its paired load in each display bin, including across tier transitions.
    stride = next(s for s in (60, 900, 3600, 21600, 86400) if end - start <= 1600 * s)
    filters = "band=?"
    params = [band]
    for key, value in (("metric", metric), ("device", device)):
        if value:
            filters += f" AND {key}=?"
            params.append(value)
    rows = db.execute(
        f"""SELECT t/max(step,?)*max(step,?) AS bucket,
            metric,device,min(low) AS low,max(high) AS high,sum(total)/sum(n) AS mean,
            sum(n) AS n,max(step) AS resolution
            FROM telemetry WHERE step IN (60,900,3600) AND t>=? AND t<? AND {filters}
            GROUP BY bucket,metric,device ORDER BY bucket LIMIT 40001""",
        (stride, stride, start, end, *params),
    ).fetchall()
    if len(rows) > 40000:
        raise ValueError
    # A single max() controls SQLite's bare columns, selecting the matching row.
    peaks = db.execute(
        f"""SELECT t/max(step,?)*max(step,?) AS bucket,metric,device,
            max(high),peak,load FROM telemetry
            WHERE step IN (60,900,3600) AND t>=? AND t<? AND {filters}
            GROUP BY bucket,metric,device""",
        (stride, stride, start, end, *params),
    )
    pairs = {(r[0], r[1], r[2]): r[4:] for r in peaks}
    return dict(
        stride=stride,
        rows=[dict(r, peak=pairs[r[:3]][0], load=pairs[r[:3]][1]) for r in rows],
        idle=histogram(db, start, end),
    )


def storage(db, start, end):
    drives = {}
    for r in db.execute(
        "SELECT * FROM smart WHERE updated>=? AND updated<? ORDER BY updated",
        (start, end),
    ):
        data = json.loads(r["data"])
        resets = data.pop("_resets", {})
        d = drives.setdefault(
            r["device"],
            dict(label=r["label"], first=r["updated"], base=data, reset=[], changes={}),
        )
        for key, ts in resets.items():
            if ts > d["first"] and key not in d["reset"]:
                d["reset"].append(key)
        for key, value in data.items():
            if type(value) is not int or key not in d["base"]:
                continue
            if value < d.get("data", {}).get(key, value) and key in (
                "total_data_written",
                "media_errors",
                "num_err_log_entries",
                "unsafe_shutdowns",
            ):
                d["reset"].append(key)
            if r["updated"] > d["first"]:
                d["changes"][key] = value - d["base"][key]
        # A missing endpoint cannot support a change for the selected range.
        for key in list(d["changes"]):
            if key in d["reset"] or key not in data:
                d["changes"].pop(key)
        d.update(updated=r["updated"], data=data)
    return drives
