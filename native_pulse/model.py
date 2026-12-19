"""Pulse's rolling charts and alert rules, independent of Qt and the transport."""

from collections import defaultdict, deque
import math

SAMPLES = 120
LOAD = (70, 88, 100)
TEMPS = {"cpu": (58, 75, 88), "gpu": (58, 80, 95), "hotspot": (70, 92, 105),
         "mem_temp": (76, 90, 100), "drive": (42, 58, 70), "board": (36, 48, 60)}
SPACE = (72, 88, 97)
POWER = {"cpu": 142, "gpu": 230}
WORDS = ("IDLE", "NOMINAL", "BUSY", "WARM", "HOT")
TEMP_STEPS = (5, 10, 20, 25)
CLOCK_STEPS = (100, 250, 500, 1000, 1250)


def number_or_none(value):
    # json.loads also accepts NaN and Infinity. They break range calculations
    # and exceptions escaping a Qt paint callback can terminate the viewer.
    try:
        return value if type(value) in (float, int) and math.isfinite(value) else None
    except OverflowError:
        return None


def clean_reading(row):
    """Keep unknown or missing sensors local to their own readouts."""
    def fields(source, keys):
        source = source if isinstance(source, dict) else {}
        return {key: number_or_none(source.get(key)) for key in keys}

    cpu = fields(row["cpu"], ("usage", "temp", "power", "clock", "clock_avg", "active", "cores"))
    loads = row["cpu"].get("core_loads")
    groups = row["cpu"].get("core_groups")
    if isinstance(loads, list) and loads:
        cpu["core_loads"] = [number_or_none(v) for v in loads]
        if (isinstance(groups, list) and all(type(g) is int and g > 0 for g in groups)
                and sum(groups) == len(loads)):
            cpu["core_groups"] = groups
    gpu = fields(row.get("gpu"), ("usage", "temp", "power", "clock", "hotspot", "mem_temp",
                                  "fan_rpm", "fan_max_rpm", "vram_used_gb", "vram_total_gb", "vram_pct"))
    net = fields(row.get("net"), ("up_bps", "down_bps"))
    if isinstance(row.get("net"), dict) and isinstance(row["net"].get("iface"), str):
        net["iface"] = row["net"]["iface"]
    drives = []
    if isinstance(row.get("drives"), list):
        for item in row["drives"][:4]:
            drive = fields(item, ("used_pct", "temp"))
            if isinstance(item, dict) and isinstance(item.get("label"), str):
                drive["label"] = item["label"]
            drives.append(drive)
    return {"warm_notice": row.get("warm_notice") is True,
            "notice": row["notice"][:16] if isinstance(row.get("notice"), str) else "",
            "ts": row["ts"], "cpu": cpu, "gpu": gpu, "net": net, "drives": drives,
            "mem": fields(row.get("mem"), ("percent", "used_gb", "total_gb")),
            "disk": fields(row.get("disk"), ("read_bps", "write_bps")),
            "mobo_temp": number_or_none(row.get("mobo_temp"))}


def heat(value, bands):
    if value is None or not bands:
        return 0
    cool, warm, hot = bands
    if value <= cool:
        return 0
    if value >= hot:
        return 1
    if value < warm:
        return 0.5 * (value - cool) / (warm - cool)
    return 0.5 + 0.5 * (value - warm) / (hot - warm)


def power_bands(unit):
    return tuple(POWER[unit] * f for f in (0.55, 0.8, 1))


def rate(value):
    if value is None:
        return "–", ""
    for power, unit in enumerate(("B/s", "KB/s", "MB/s", "GB/s")):
        if value < 1024 or power == 3:
            digits = 2 if power == 3 else int(power == 2 and value < 100)
            return f"{value:.{digits}f}", unit
        value /= 1024


def rate_limit(values):
    peak = max(16384, max((v for v in values if v is not None), default=0))
    unit = 1024 ** min(3, int(math.log(peak, 1024)))
    base = 10 ** math.floor(math.log10(peak / unit))
    step = next(n * base for n in (1, 2, 5, 10) if n * base * unit >= peak)
    return unit * (1024 if step >= 1000 and peak <= 1024 * unit else step)


def fit_range(values, steps, previous):
    """Four equal intervals, with headroom and hysteresis when zooming in."""
    data = [v for v in values if v is not None]
    if not data:
        return None
    low, high = min(data), max(data)
    for step in steps:
        span, margin = 4 * step, step / 10
        extent = high - low + 2 * margin
        if extent > span:
            continue
        if previous and previous[0] <= low - margin and previous[1] >= high + margin:
            if previous[1] - previous[0] == span or extent > 0.85 * span:
                return previous
        center = round((low + high - span) / (2 * step)) * step
        for start in (center, math.floor((low - margin) / step) * step):
            if start <= low - margin and start + span >= high + margin:
                return start, start + span
    step = steps[-1]
    start = math.floor(low / step) * step
    return start, max(start + 4 * step, math.ceil(high / step) * step)


class Pulse:
    def __init__(self):
        self.data = {}
        self.history = defaultdict(lambda: deque(maxlen=SAMPLES))
        self.ranges = {}
        self.levels = defaultdict(lambda: deque(maxlen=6))
        self.alerts = {}
        self.status = {}
        self.accent = {}
        self.samples = 0

    def _hold(self, name, level, reason=""):
        # A pair of consecutive readings confirms a level. Keep the highest
        # confirmed pair in the last six readings, including its sensor name.
        recent = self.levels[name]
        recent.append((level, reason))
        best, why = (level, reason) if len(recent) == 1 and level < 3 else (0, "")
        for (a, _), (b, label) in zip(recent, list(recent)[1:]):
            if min(a, b) >= best:
                best, why = min(a, b), label
        self.alerts[name] = best
        return WORDS[best] + (" · " + why if best >= 3 and why else "")

    def _unit(self, name, s):
        load, temp, power = s.get("usage"), s.get("temp"), s.get("power")
        self.history[name + ".usage"].append(load)
        self.history[name + ".temp"].append(temp)
        self.history[name + ".power"].append(power)
        clock = s.get("clock_avg") if s.get("clock_avg") is not None else s.get("clock")
        self.history[name + ".clock"].append(clock)
        sensors = [(heat(temp, TEMPS[name]), "", temp)]
        if name == "gpu":
            for key, label in (("hotspot", "HOTSPOT "), ("mem_temp", "VRAM ")):
                value = s.get(key)
                sensors.append((heat(value, TEMPS[key]), label, value))
        hottest, label, value = max(sensors, key=lambda x: x[0])
        busy = max(heat(load, LOAD), heat(power, power_bands(name)))
        self.accent[name] = max(hottest, busy)
        present = any(v is not None for v in (load, temp, power, clock, s.get("hotspot"), s.get("mem_temp")))
        level = (4 if hottest >= 0.75 else 3 if hottest >= 0.4 else 2 if busy >= 0.5
                 else 0 if load is not None and load < 8 else 1)
        reason = f"{label}{value:.0f}°" if value is not None else ""
        self.status[name] = self._hold(name, level if present else 0, reason)
        if not present:
            self.status[name] = "NO DATA"
            self.alerts[name] = 0

    def record(self, reading):
        """Both /history and /stream normally include the same last sample."""
        if not isinstance(reading, dict) or not isinstance(reading.get("cpu"), dict):
            return False
        ts = number_or_none(reading.get("ts"))
        if ts is None or ts == self.data.get("ts"):
            return False
        reading = clean_reading(reading)
        self.data = reading
        self.samples += 1
        for name in POWER:
            self._unit(name, reading.get(name) or {})
        gpu = reading.get("gpu") or {}
        vram = gpu.get("vram_pct")
        if vram is None and (gpu.get("vram_total_gb") or 0) > 0 and gpu.get("vram_used_gb") is not None:
            vram = number_or_none(100 * gpu["vram_used_gb"] / gpu["vram_total_gb"])
        self.history["gpu.vram"].append(vram)
        for key in ("gpu.hotspot", "mem.percent", "net.down_bps", "net.up_bps",
                    "disk.read_bps", "disk.write_bps"):
            section, field = key.split(".")
            self.history[key].append((reading.get(section) or {}).get(field))
        for key in ("cpu.temp", "gpu.temp", "gpu.hotspot", "cpu.clock"):
            steps = CLOCK_STEPS if key == "cpu.clock" else TEMP_STEPS
            self.ranges[key] = fit_range(self.history[key], steps, self.ranges.get(key))
        memory = self.history["mem.percent"][-1] or 0
        self._hold("mem", 4 if memory >= 95 else 3 if memory >= 88 else 0)
        storage = heat(reading.get("mobo_temp"), TEMPS["board"])
        for drive in (reading.get("drives") or [])[:4]:
            storage = max(storage, heat(drive.get("temp"), TEMPS["drive"]),
                          heat(drive.get("used_pct"), SPACE))
        self._hold("store", 4 if storage >= 1 else 3 if storage >= 0.5 else 0)
        return True
