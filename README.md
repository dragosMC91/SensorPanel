# Sensor Panel — Waveshare 7″ (CachyOS / KDE Wayland)

A hardware sensor panel rendered as an HTML page in Chrome kiosk mode on a
Waveshare 7″ 1024×600 secondary display. Recreates the old Windows
InfoPanel + HWiNFO setup with a small Python collector reading real Linux
sensors and pushing them to the browser once per second. An optional
[native Pulse viewer](#native-pulse) uses the same readings with a smaller
memory footprint.

![All nine panel designs side by side on the comparison page](docs/designs.gif)

*The design comparison page (`designs/index.html`) with all nine panels running:
the production original on live sensor data, and the eight pure-CSS alternatives
on the synthetic load sweep.*

```
collector.py  ──JSON over SSE──▶  index.html in Chrome --kiosk
  reads sensors 1×/sec              binds values to DOM nodes
  serves /metrics + /stream         over background.png + animated GIFs
```

Everything runs on localhost. No cloud, no external calls.

## What's on this machine (auto-discovered)

| Panel field        | Source                                             | Works now |
|--------------------|----------------------------------------------------|-----------|
| CPU usage / active / per-core load | `psutil` (Ryzen 7 5800X3D, 8c/16t); cores grouped by shared L3 from sysfs | ✅ |
| CPU clock (max + average) | `psutil.cpu_freq(percpu=True)`              | ✅ |
| CPU temp           | `k10temp` → `Tctl`                                 | ✅ |
| CPU power (W)      | `zenpower` hwmon: core + SoC rails = package power | ⚠️ needs zenpower3 (AUR) |
| GPU usage/temp/power/VRAM/clock | RX 6800 `card1`: `gpu_busy_percent`, `amdgpu` hwmon, `mem_info_vram_*` | ✅ |
| GPU hotspot / VRAM temp / fan RPM | `amdgpu` hwmon: `junction`, `mem`, `fan1_input` | ✅ |
| Memory %           | `psutil`                                           | ✅ |
| Network up/down    | `psutil` (active iface auto-detected → `wlan0`)    | ✅ |
| NVMe 970 / 980     | `nvme` hwmon                                       | ✅ |
| SATA KC600 / SPCC  | `drivetemp` hwmon                                  | ⚠️ needs `modprobe drivetemp` |
| Mobo temp          | ASUS WMI hwmon exposes no temp sensor              | ⚠️ needs nct6775 / asus-wmi-sensors |

Anything unavailable renders as a dimmed dash — the panel never blanks or
crashes.

The four slots are Kingston KC600, SPCC, Samsung 970 EVO Plus and Samsung
980 PRO. The original page masks obsolete artwork labels in CSS. Keep slot
order consistent if you customize the page.

## Hardware health and history

Once the updated collector is running, open [Pulse](http://localhost:8777/dashboard)
on the main monitor. Both viewers can close while the collector keeps recording.
The original page, kiosk startup, live JSON, SSE and 120-sample backfill stay at
their existing URLs. The collector adds fields for fans, GPU memory clock and
a short optional notice. No history daemon or browser is needed.

With both systemd user services enabled, the collector starts at login and
the kiosk opens with the KDE desktop. The dashboard opens on demand. A reboot
starts a new session and keeps committed history.

### Native Pulse on the Waveshare

The same 1024 × 600 layout shows corrected drive names during normal operation.
In the second row, a simulated fan fault appears above the drives while the CPU
and GPU charts stay visible.

| Before | After |
|---|---|
| ![Original Native Pulse with normal readings](docs/health/before-healthy.png) | ![Updated Native Pulse with corrected drive labels](docs/health/after-healthy.png) |
| ![Original panel showing a warm CPU](docs/health/before-warning.png) | ![Updated panel showing the same warm CPU and a fan2 fault](docs/health/after-warning.png) |

### Dashboard on the main monitor

These examples use test data. The orange peak reached 86°C at 74% CPU load.
The break in the trace marks a simulated outage.

![CPU temperatures and load over 24 hours with the previous day's mean for comparison](docs/health/temperatures.png)

<details>
<summary>Explore the other five dashboard views and the missing-sensor display</summary>

**Overview** tracks session peaks, local times and load at each peak.

![Overview with session peaks and a GPU incident awaiting review](docs/health/overview.png)

**Cooling** compares the hotspot difference at similar GPU loads.

![Cooling chart with hotspot difference and GPU load](docs/health/cooling.png)

**Power** compares median GPU watts and time spent idle.

![GPU power and idle time across two periods](docs/health/power.png)

**Storage** shows cached SMART readings and changes over the selected period.

![SMART status and counter changes for two SATA and two NVMe drives](docs/health/storage.png)

**Events** groups recurring incidents and suggests what to check next.

![A simulated GPU reset with an acknowledgment button](docs/health/events.png)

**Missing sensors** show dashes on Native Pulse. A question mark flags an
unavailable monitoring source.

![Native Pulse with missing readings and unavailable SMART data](docs/health/after-missing.png)

</details>

[Verification results and performance measurements](docs/health/README.md)

### How to use the analytics

1. Before a game, use **Overview → Reset session**. It clears the current
   collector's in-memory peaks only. Afterward read peak, local time and load.
   Reconnecting a viewer keeps the session. Restarting the collector begins
   another. Use time ranges for earlier games.
2. **Temperatures** defaults to 24 hours. Choose a sensor, hover over a spike
   and check its actual load. Set From, Until and Compare from for an equal
   elapsed-time comparison. Clear Compare from for the immediately preceding
   period. Use **Apply** to refresh a historical view. Choose the same load band
   to compare like samples. GPU edge, hotspot, VRAM and GPU RPM use GPU load.
   The rest use CPU load as context, including drives and board.
3. **Cooling** shows hotspot minus edge paired before aggregation. Select
   sustained load Δ for the baseline after 30 s at ≥80% GPU. Check fan speed
   at similar loads. A larger gap alone cannot diagnose a cooler fault.
4. **Power** compares time-weighted median GPU watts and qualifying minutes.
   View memory clock in MHz and load alongside power. Defaults require GPU
   ≤10%, CPU ≤15% and valid positive GPU watts for 30 s before counting.
   This proxy excludes sustained busy periods but cannot identify games,
   low-load shaders or background applications. It measures GPU telemetry,
   not electricity at the wall. Missing clock is independent. Keep both
   displays enabled for comparable runs.
5. **Storage** shows cached status and snapshot-to-snapshot changes. The first
   observation establishes a baseline. Each UTC day retains the latest fresh
   snapshot per hashed model and serial (or WWN). A replacement starts its own
   history. Values may cover less than the requested interval. Check both dates.
   A log increase alone is informational. Review media errors separately.
6. **Events** filters by severity and exact device name. Occurrences within
   an hour of the previous matching incident share a group. Acknowledge after
   checking the suggestion. This keeps the record and any active condition.
   Recurrence reopens a group. The panel shows a component and additional count
   in the storage header. A question mark indicates missing monitoring.
   The existing two-reading color feedback is separate from durable alerts.
   Ordinary sustained heat shows amber until recovery and stays in Events.
   Critical temperatures and hardware faults remain on the panel until
   acknowledged and no longer active. Only Native Pulse shows these notices.

### Sources and limits

The collector runs as the owner. Optional Arch packages `python-dbus` and
`udisks2` provide cached [SMART data](https://storaged.org/doc/udisks2-api/2.7.5/gdbus-org.freedesktop.UDisks2.NVMe.Controller.html).
The panel requests no authentication, refresh or drive test. It checks every
five minutes and marks updates older than two hours stale. SATA vendor write
units are not inferred. Drive temperatures still use configured model matches,
so use distinct matches. SMART identity is independent of slot and kernel name.
The optional unprivileged `journalctl` follower only sees permitted new kernel
and smartd messages while connected. It cannot certify log completeness.
No smartd installation is required. Set `health.journal=false` to disable it.
No raw log text, serials or arbitrary SQL are served.

Check fan2 and fan5 against firmware or physical wiring before changing
`[fans]` in `config.toml`. A confirmed header could use
`fan2 = { label="CPU fan", expected="always", minimum=300, grace=20 }`.
Use `expected="warm", above=60` for a fan expected only at CPU ≥60°C.
Use a per-header `cooldown` (default 300 s) to limit repeat notifications.
Unassigned headers and GPU fan stop never trigger stopped-fan incidents.
Names are series keys, so keep them distinct and stable.

The [5800X3D specification](https://www.amd.com/en/products/processors/desktops/ryzen/5000-series/amd-ryzen-7-5800X3D.html)
sets the CPU maximum at 90°C, overriding the generic 95°C reading. Earlier
80°C warning is a local margin. Other warning/critical pairs use the existing
Pulse warm/hot colors as local preferences, not manufacturer limits. GPU
80/95, hotspot 92/105, VRAM 90/100, board 48/60 and drives 58/70 °C.
Edit `[temperatures]` for duration, hysteresis and cooldown per sensor
(a drive label can override Drive). Critical bypasses dwell. Default warning
dwell is 15 s CPU, 20 s GPU sensors and 30 s elsewhere. Recovery requires
4°C below warning (3°C board/drives), with a 300 s repeat cooldown.

### Read-only queries

Use SQLite 3 with JSON and window functions. Open the database as the owner.

```sh
db="${XDG_STATE_HOME:-$HOME/.local/state}/sensor-panel/metrics.db"
sqlite3 -readonly -header -column "$db"
```

All times except SMART day numbers are UTC Unix seconds. Local conversions
apply the host time zone at the observation, including daylight saving.
Intervals use bucket starts in [start, end). Align custom queries to the
stored resolution. The browser interprets ambiguous local inputs as the first
occurrence. Use epochs for the repeated hour. No interpolation across empty
bins. Shorter gaps inside a bin reduce its count. The dashboard groups
large ranges into wider display bins while retaining the peak and paired load.

* `telemetry(step,t,metric,device,band,n,total,low,high,peak,load)` has one
  row per interval and series. `peak` is the maximum's original time and
  `load` the simultaneous percentage. Use sum(total)/sum(n) for means.
  `band=-1` includes all samples. For temp, rpm, delta and loaded, 0 to 90
  in tens selects a separate load band (90 includes 100). Never sum both.
  Units are °C for temp, delta and loaded, % for load, W for watts, MHz for
  GPU memory clock (clock), and RPM for rpm.
* `idle(step,t,watts,seconds)` is a time histogram. `smart(device,day,label,updated,data)`
  uses UTC day numbers and JSON counters, with total_data_written in bytes.
  `events(id,source,device,label,summary,severity,suggestion,first,last,count,ack)`
  uses a nullable acknowledgment time.
* Only the last 120 original samples stay in RAM. The background writer
  commits roughly once per minute and on incidents. A sudden exit can lose
  the unfinished batch. Blocked writes retry in bounded memory. Check Overview
  for storage failures and lost batches. Minute data lasts seven days, 15-minute
  data 90 days and hourly data 730 days. Complete groups move atomically and
  may remain finer until the next complete boundary. SMART and events persist.
* Loopback GET `/api/status`, `/api/events?severity=warning&device=GPU`
  (100 groups per page, pass the last group's last and id as until and before),
  `/api/storage?start=...&end=...` and
  `/api/trends?start=...&end=...&metric=temp&device=CPU&band=-1`.
  Supply integer epochs for up to 731 days. Filter if over 40,000 trend rows.
  POST actions are same-origin with a custom header. Keep the server on loopback.

Paste these six examples in the SQLite prompt.

```sql
-- Yesterday's CPU maximum, using local midnight boundaries
SELECT high AS celsius,datetime(peak,'unixepoch','localtime') AS local_time,load
FROM telemetry WHERE device='CPU' AND metric='temp' AND band=-1
AND t>=unixepoch('now','localtime','start of day','-1 day','utc')
AND t<unixepoch('now','localtime','start of day','utc')
ORDER BY high DESC,peak LIMIT 1;

-- Three months of paired, sustained hotspot differences at 90–100% GPU
SELECT date(t,'unixepoch','localtime') AS day,sum(total)/sum(n) AS delta_c,sum(n)
FROM telemetry WHERE device='GPU' AND metric='loaded' AND band=90
AND t>=unixepoch('now','-3 months') GROUP BY day ORDER BY day;

-- Daily fan speeds
SELECT date(t,'unixepoch','localtime') AS day,device,min(low),sum(total)/sum(n),max(high)
FROM telemetry WHERE metric='rpm' AND band=-1 AND t>=unixepoch('now','-30 days')
GROUP BY day,device ORDER BY day,device;

-- Writes within this month, limited to observed snapshots
WITH samples AS (
 SELECT device,label,updated,json_extract(data,'$.total_data_written') AS bytes,
 json_extract(data,'$._resets.total_data_written') AS reset_at
 FROM smart WHERE updated>=unixepoch('now','localtime','start of month','utc')
), diffs AS (
 SELECT *,lag(bytes) OVER (PARTITION BY device ORDER BY updated) AS prev FROM samples
)
SELECT label,datetime(min(updated),'unixepoch','localtime') AS since,
 datetime(max(updated),'unixepoch','localtime') AS through,
 CASE WHEN max(reset_at)>min(updated) OR max(bytes<prev) THEN 'counter reset'
 WHEN count(bytes)<2 OR count(bytes)<count(*) THEN 'missing baseline or unsupported'
 ELSE round((max(bytes)-min(bytes))/1e9,3) END AS estimated_GB
FROM diffs GROUP BY device;

-- Change the local cutoff to compare median idle watts on either side
WITH bins AS (
 SELECT t>=unixepoch('2026-12-01','utc') AS after,watts,sum(seconds) AS duration
 FROM idle GROUP BY after,watts
), ranked AS (
 SELECT *,sum(duration) OVER (PARTITION BY after ORDER BY watts) AS cumulative,
 sum(duration) OVER (PARTITION BY after) AS total FROM bins
)
SELECT after,avg(watts) AS median_W,total/60 AS minutes FROM ranked
WHERE cumulative>=total/2 AND cumulative-duration<=total/2 GROUP BY after;

-- Latest incident, including acknowledged groups
SELECT datetime(last,'unixepoch','localtime') AS local_time,label,severity,summary,
 count,ack,suggestion FROM events ORDER BY last DESC LIMIT 1;
```

An absent period means insufficient data. For rollback, stop the collector
and viewer user services, restore the previous checkout and configuration,
then start whichever services were running. Leave the state directory intact
for later queries. Copy the whole directory while stopped to back it up.

## Quick start

> **Platform.** This was developed and tested only on **Arch Linux (CachyOS)
> with KDE Plasma 6 on Wayland**, against an AMD CPU + AMD GPU. Nothing here is
> portable by design: `setup.sh` installs packages with `pacman`, the sensor
> mapping assumes `amdgpu` / `k10temp`, and the window placement uses KDE's
> `kwriteconfig6` / KWin scripting. On another distro, desktop, or an Intel or
> NVIDIA machine, expect to do the wiring yourself — `collector.py` itself is
> just stdlib + `psutil` reading sysfs, so it's the portable part.
>
> **`setup.sh` is not a quiet installer — read it before running it.** It uses
> `sudo` to install packages, `modprobe`s `drivetemp` and writes
> `/etc/modules-load.d/drivetemp.conf`, then installs systemd **user** units for
> the collector and the kiosk. Every step is listed below if you'd rather do them
> by hand. Note also that the optional motherboard-temp fix asks you to boot with
> `acpi_enforce_resources=lax`, which relaxes a kernel safety check on ACPI-owned
> I/O regions — it's a common lm-sensors workaround, but it's your call, not a
> default.

```bash
cd ~/Documents/sensor-panel
./setup.sh          # installs deps, loads drivetemp, enables the collector and
                    # kiosk services, installs the KWin rule
```

The kiosk runs as a systemd user service, `sensor-panel-kiosk`, started with the
desktop session. Open it now without logging out:

```bash
systemctl --user start sensor-panel-kiosk   # full-screen on the Waveshare (HDMI-A-1)
```

If the kiosk crashes or is OOM-killed, systemd restarts it within a few
seconds. When a package upgrade replaces the Chrome binary,
`sensor-panel-kiosk-update.path` restarts the kiosk on the new version 30 s
later; a Chrome left running across its own upgrade can fail to open new
renderer processes and show a dead page. One case it can't see: a crashed
*tab* ("Aw, Snap") inside a browser that is still running.

To close it: `Alt+F4`, `pkill -f sensor-panel-chrome`, or
`systemctl --user stop sensor-panel-kiosk`. A clean exit like these is left
closed; it comes back on the next login or `start`.

The default Chrome kiosk opens **Pulse** (`designs/pulse/`). For lower RAM
usage, see [Native Pulse](#native-pulse). To show the
original panel or another design, set `PANEL_URL` for the service:

```bash
systemctl --user edit sensor-panel-kiosk      # add, then save:
#   [Service]
#   Environment=PANEL_URL=http://localhost:8777/                            # original
#   Environment=PANEL_URL=http://localhost:8777/designs/verdict/index.html  # any design
systemctl --user restart sensor-panel-kiosk
```

What Pulse shows: for CPU and GPU, load and temperature as two big numbers
over a 2-minute chart (load fill, temperature line on a scale zoomed to the
window, so every degree of drift is visible and the right-hand axis reads it
off). Below are power, clock and per-core load (CPU, one bar per core grouped
by CCX) or hotspot, power, clock and VRAM (GPU). A small fan in the GPU header
turns while the GPU fan spins, faster as it speeds up, and stands still in
zero-RPM fan stop. The status chip says IDLE / NOMINAL / BUSY, or WARM / HOT
plus the sensor that's hot (`HOT · HOTSPOT 103°`). Only temperatures, nearly
full memory or a nearly full drive raise an alert, and a panel outlines amber
or red only once the condition has held for two readings. It then stays
outlined for five readings after the condition clears.

Pulse limits repaints to keep CPU usage low. Chrome draws frames
only while something animates, so nothing animates between readings: numbers,
colours, dots and charts all snap once per second. The fan is the one
exception, a stepped compositor-only rotation (~15 frames/s) that runs only
while the real fan spins. `launch-kiosk.sh` also turns off extensions, sync
and background networking.

### Native Pulse

Chrome remains the default. The optional PyQt6 viewer draws Pulse with
QPainter. It backfills the charts from `/history`, listens to `/stream` and
falls back to `/metrics` between reconnects. Both viewers can share the same
collector. No additional hardware reads are needed.

![Native Pulse with two minutes of sensor history](docs/native-pulse.png)

#### Preview in a window

Use the normal [quick start](#quick-start) to set up the collector and
kiosk first. On CachyOS or Arch with KDE Wayland, install the optional Qt
packages and run the viewer from this checkout.

```bash
sudo pacman -S --needed python-pyqt6 qt6-base
cd ~/Documents/sensor-panel
python3 -m native_pulse
```

This opens a normal window alongside the existing kiosk. Close the window
when finished. To use another collector, add `--origin http://127.0.0.1:8777`
with the appropriate host and port.

#### Use native Pulse at login on this PC

The following commands select the renderer for your **systemd user service**
on this machine. They preserve the Chrome profile and other service overrides.
The kiosk starts when you log into Plasma after boot. It needs a graphical
session to draw the window.

From the checkout, refresh the KWin placement script if upgrading an
existing installation. The hidden desktop entry lets KDE identify the
viewer without creating another autostart item.

```bash
./install-kwin-rule.sh
install -Dm644 native_pulse/chrome-localhost-pulse.desktop \
  ~/.local/share/applications/chrome-localhost-pulse.desktop
systemctl --user edit --stdin --drop-in=90-renderer.conf sensor-panel-kiosk.service <<'EOF'
[Unit]
Description=Sensor panel kiosk (native Pulse on the Waveshare)

[Service]
Environment=PANEL_RENDERER=native
Environment=PANEL_OUTPUT=HDMI-A-1
EOF
systemctl --user disable --now sensor-panel-kiosk-update.path
systemctl --user enable sensor-panel-kiosk.service
systemctl --user restart sensor-panel-kiosk.service
```

`systemctl edit` writes `~/.config/systemd/user/sensor-panel-kiosk.service.d/90-renderer.conf`
and reloads the user manager. The browser upgrade watcher is disabled because
Chrome updates do not affect native Pulse. Running `setup.sh` again preserves
this selection.

Check the running application and its output with the following commands.

```bash
systemctl --user status sensor-panel-kiosk.service
journalctl --user -u sensor-panel-kiosk.service -b -n 15
```

Look for `python3 -m native_pulse` and `[pulse] requested fullscreen on HDMI-A-1`.
If the journal says the viewer is waiting for the output, check the connector
name with `kscreen-doctor -o`. Native Pulse waits for that screen at login and
hides when it disconnects. On another connector, change `PANEL_OUTPUT` above
and run `PANEL_OUTPUT=<connector> ./install-kwin-rule.sh` with that same name.
The fullscreen viewer uses the Wayland app ID `chrome-localhost-pulse` so
the existing KWin rule and containment script recognize it. KWin can override
Qt's requested screen, so the script checks the actual output at startup
and moves Pulse back to the Waveshare if needed. If you customized
`PANEL_APP_MATCH` during installation, set it in the drop-in too and name
the installed desktop file `<your-prefix>-pulse.desktop`.

Native Pulse uses the origin of `PANEL_URL` to find the collector. Only
Chrome uses the URL path and query to select other designs or demo modes.
The native kiosk uses `/usr/bin/python3` by default. To run it in a virtual
environment, set `PANEL_PYTHON` to that environment's Python executable
in the same service drop-in and make sure it has PyQt6 installed.

#### Switch back to Chrome

```bash
systemctl --user edit --stdin --drop-in=90-renderer.conf sensor-panel-kiosk.service <<'EOF'
[Service]
Environment=PANEL_RENDERER=chrome
EOF
systemctl --user enable --now sensor-panel-kiosk-update.path
systemctl --user restart sensor-panel-kiosk.service
```

Run the native tests with `python3 -m unittest discover -s tests -v`.
They use Qt's offscreen platform and leave the running kiosk alone.

#### Resource measurements

These figures predate the move to the Ryzen 7 5800X3D and were taken on
the earlier 12-core CPU. Both displays consumed the same live 1 Hz
feed. Chrome stayed on the Waveshare. Native Pulse ran fullscreen on an
isolated 1024×600 virtual KWin output. The table excludes the compositors.

| Component | Mean RAM (PSS) | CPU (% of one logical core) |
|---|---:|---:|
| Chrome kiosk and subprocesses | 461.8 MiB | 1.41% |
| Native Pulse | 43.0 MiB | 1.18% |
| Shared collector | 17.0 MiB | 5.93% |

After startup, the benchmark sampled Linux `smaps_rollup` every five seconds
for one minute. PSS apportions shared pages across processes. CPU is the
change in CPU time divided by elapsed time. The Chrome total covers both
the systemd kiosk service and the separate Chrome application scope.
With one display plus the collector, the measured totals were about
479 MiB for Chrome and 60 MiB for native Pulse. Actual usage varies with
the compositor, font configuration, other running applications and load.

### Chrome's on-device AI model (4 GB) must stay off in the kiosk profile

Chrome can download its on-device AI model (Gemini Nano) into any profile on a
machine with enough VRAM. It did that to the kiosk profile on 2026-07-11: a
4 GB `weights.bin` in
`~/.local/share/sensor-panel-chrome/OptGuideOnDeviceModel/`, which the panel
never uses. The flags in `launch-kiosk.sh` did not prevent it.

It was switched off on 2026-12-13 (Chrome 159). The setting is stored per
`--user-data-dir`, in that profile's `Local State` file, not in this repo.
Turning it off in the normal Chrome profile does nothing for the kiosk, and a
new or deleted kiosk profile starts with it on again.

Check, e.g. after a Chrome upgrade:

```bash
du -sh ~/.local/share/sensor-panel-chrome   # about 260 MB is normal, 4 GB means the model is back
```

If it is back, turn it off in the kiosk's own profile:

```bash
systemctl --user stop sensor-panel-kiosk
google-chrome-stable --user-data-dir="$HOME/.local/share/sensor-panel-chrome"
#   Settings → AI innovations → On-device AI → off, then close the window
systemctl --user start sensor-panel-kiosk
```

Or without the GUI, while the kiosk is stopped (this is what was done here;
Chrome deleted the model by itself within a minute of the next start):

```bash
python3 - <<'EOF'
import json, os
f = os.path.expanduser("~/.local/share/sensor-panel-chrome/Local State")
d = json.load(open(f))
d.setdefault("optimization_guide", {})["on_device_foundational_model_user_settings"] = False
json.dump(d, open(f, "w"))
EOF
```

The key name is what Chrome 159 writes when the toggle is switched off. If a
later version renames it, use the GUI and compare `Local State` before and
after. Don't delete the model folder by hand: with the setting still on,
Chrome may download it again.

`./launch-kiosk.sh` still works on its own (e.g. `PANEL_URL=… ./launch-kiosk.sh`)
while the service is stopped. To preview without the kiosk, open
<http://localhost:8777/> in a normal browser window.

## Files

| File | Purpose |
|------|---------|
| `collector.py`        | Reads sensors 1×/s; serves `/metrics` (JSON), `/stream` (SSE, one event per new reading), `/history` (the last 2 min of readings, for Pulse's charts) + static assets. Stdlib `http.server` + `psutil` only. |
| `config.toml`         | The discovered sensor→field mapping (hwmon chips, drive matches, network iface). Portable & tweakable. |
| `index.html` / `style.css` / `app.js` | 1024×600 frontend. Background layer + animated GIF layers + absolutely-positioned live text. |
| `launch-kiosk.sh`     | Opens Chrome or native Pulse on the Waveshare (run by `sensor-panel-kiosk.service`). |
| `native_pulse/`        | Optional PyQt6 display, collector client and Pulse chart and alert logic. |
| `install-kwin-rule.sh`| Installs the KWin window rule (pins the kiosk to `HDMI-A-1`) **and** the containment KWin script (keeps every other window off it). |
| `kwin-script/`        | KWin script package (`sensorpanelcontain`) that moves any non-kiosk window that opens on the Waveshare back to the main screen. |
| `collector.service`   | systemd **user** unit to autostart the collector. |
| `sensor-panel-kiosk.service` | Starts the kiosk with the desktop session and restarts the selected renderer if it crashes. |
| `sensor-panel-kiosk-update.{path,service}` | Restart the kiosk after a Chrome/Chromium upgrade replaces the browser binary. |
| `setup.sh`            | One-shot installer for all of the above. |
| `designs/`            | Pure-CSS alternative frontends and a side-by-side comparison page — see [Design alternatives](#design-alternatives). |
| `.claude/skills/validate-designs/` | Claude Code skill + script that checks the comparison page in headless Chrome. |

## Assets

Only `assets/background.png` — my own Canva layout, already updated to show
**VRAM** instead of FPS — ships with this repo. The five animated GIF layers are
third-party art I didn't create, so they're **not redistributed here** and are
gitignored. The panel runs fine without them: you just get the background plus
the live readouts, with broken-image slots where the animations would sit.

To restore the full look, drop your own GIFs into `assets/` at roughly these
sizes (they're scaled by the `CALIBRATION` block in `style.css`, so exact
dimensions aren't critical — aspect ratio is):

| File | Size | Role |
|------|------|------|
| `circle.gif` | 540×540 | the six gauge spheres (usage / power / temp, CPU + GPU) |
| `center.gif`  | 500×500 | the chip tunnel in the middle of the board |
| `cpu.gif`     | 245×246 | CPU cooler icon, next to "CPU STATS" |
| `gpu.gif`     | 270×80  | graphics-card icon, next to "GPU STATS" |
| `shard.gif`   | 468×468 | the magenta bursts in the four corners |

The demo screenshot `real-panel-screenshot.jpeg`, the animation at the top of
this README (`designs.gif`) and a capture of the original panel alone
(`demo.gif`) all live in `docs/`. See
[docs/demo-gif.md](docs/demo-gif.md) for how a GIF is recorded and encoded —
screen capture on KDE Wayland has a couple of traps worth knowing about.

## Enabling the ⚠️ sensors

**CPU power** — needs the zenpower3 driver, **and** `k10temp` must be
blacklisted or zenpower can't bind (they fight over the same CPU SMU device;
installing zenpower alone does nothing — `sensors` won't show it and no
`zenpower` hwmon appears). zenpower then provides both power *and* temperature.

```bash
paru -S zenpower3-dkms
# stop k10temp from grabbing the device, and load zenpower at boot:
echo 'blacklist k10temp' | sudo tee /etc/modprobe.d/zenpower.conf
echo 'zenpower'          | sudo tee /etc/modules-load.d/zenpower.conf
# apply now without a reboot:
sudo modprobe -r k10temp && sudo modprobe zenpower
sensors | grep -iA4 zenpower        # confirm power1 (SVI2_P_Core) + power2 (SVI2_P_SoC) show up
```
`config.toml` already lists both drivers (`cpu.temp_hwmon = ["k10temp",
"zenpower"]`, `cpu.power_hwmon = ["zenpower"]`), so temp keeps working and
power lights up once zenpower is bound. The collector reports package power,
core rail plus SoC rail (`cpu.power_soc_attr`), since that sum is what the
142 W PPT limit applies to. Restart the collector afterward.

**SATA drive temps** — `setup.sh` loads `drivetemp` and persists it via
`/etc/modules-load.d/drivetemp.conf`. Manually:
```bash
sudo modprobe drivetemp
```

**Motherboard temp** — this board (TUF GAMING X570-PLUS) carries no temp in its
WMI hwmon, and it is **not** supported by `asus-ec-sensors`. Use the in-kernel
Nuvoton driver instead (no AUR needed):
```bash
sudo modprobe nct6775
sensors -j | grep -A6 nct        # look for an nct6798 chip + its labels
```
`modprobe` only loads the driver for the current boot, so the temp disappears
after a restart. Make it load on every boot:
```bash
echo nct6775 | sudo tee /etc/modules-load.d/nct6775.conf
```
If no `nct6798` chip appears, the ACPI has reserved the Super-I/O ports — add
the kernel arg `acpi_enforce_resources=lax` and reboot (systemd-boot: the
`options` line in `/boot/loader/entries/*.conf`; GRUB: `GRUB_CMDLINE_LINUX_DEFAULT`
then `sudo grub-mkconfig -o /boot/grub/grub.cfg`). Then set
`mobo.temp_hwmon = "nct6798"` and `mobo.temp_label` (e.g. `"SYSTIN"`) in
`config.toml`.

## Re-discovering on a different machine

The mapping in `config.toml` is specific to this box. On new hardware:
```bash
sensors -j                                    # all lm-sensors chips + labels
ls /sys/class/drm/card*/device/gpu_busy_percent
for f in /sys/class/hwmon/*/name; do echo "$f -> $(cat $f)"; done
lsblk -d -o NAME,MODEL,TRAN                    # drive models
```
Edit `config.toml` to match, then restart the collector.

## Display / kiosk positioning (KDE Wayland)

The Waveshare enumerates as **`HDMI-A-1`**, native mode **1024×600@59.85**,
positioned to the right of the main display. On Wayland an app can't place its
own window, so `install-kwin-rule.sh` sets up **two** things:

1. **A KWin window rule** (`sensor-panel-kiosk`) that pins the kiosk to
   `HDMI-A-1`, fullscreen + borderless + kept-above, and hidden from the
   taskbar, Alt+Tab and the pager/overview, reading the live geometry
   from `kscreen-doctor --json`. It matches by **forcing the window position**
   (see the app-id note below) — the rule's *force-screen* property is inert for
   Wayland clients on KWin 6.x, so position is what actually pins it.

2. **A KWin script** (`sensorpanelcontain`, from `kwin-script/`) that keeps every
   *other* window off the Waveshare. New windows tend to open on the "active
   screen", and the fullscreen kiosk makes the Waveshare active — so session
   restore, a browser's "make me default" popup, stray dialogs, etc. would
   otherwise pile onto the panel. The script listens for windows opening on
   `HDMI-A-1` and, unless it's the kiosk, moves them back to the main screen
   via `workspace.sendClientToScreen()` (which works where the rule can't).

> **App-id gotcha (important).** Under `--ozone-platform=wayland`, Chrome
> **ignores `--class=sensorpanel`** for the Wayland app-id. A
> `--app=http://localhost:8777/` kiosk reports its app-id (KWin `resourceClass`)
> as **`chrome-localhost__-Default`**, *not* `sensorpanel`. Both the rule and the
> script therefore match the kiosk by the stable substring **`chrome-localhost`**
> (override with `PANEL_APP_MATCH=…` when running `install-kwin-rule.sh`). The
> `--class=sensorpanel` flag in `launch-kiosk.sh` is kept only for the XWayland
> fallback.

If the window opens on the wrong screen:

1. Confirm the app-id KWin sees — run this and click the panel window:
   ```bash
   qdbus6 org.kde.KWin /KWin org.kde.KWin.queryWindowInfo
   ```
   If `resourceClass` doesn't start with `chrome-localhost`, re-run
   `PANEL_APP_MATCH=<prefix> ./install-kwin-rule.sh`, or edit the rule in
   *System Settings → Window Management → Window Rules*.
2. Check the containment script is enabled and loaded:
   ```bash
   qdbus6 org.kde.KWin /Scripting org.kde.kwin.Scripting.isScriptLoaded sensorpanelcontain
   kreadconfig6 --file kwinrc --group Plugins --key sensorpanelcontainEnabled
   ```
   Both should say `true`. Re-run `./install-kwin-rule.sh` to reinstall.
3. Or use the **XWayland pixel-positioning fallback** documented at the bottom
   of `launch-kiosk.sh` (positions by the Waveshare's `2048,0` offset).

> **Calibrating the live tuner?** The tuner (below) needs keyboard focus on the
> kiosk window. If a keypress ever seems to go nowhere, click the panel once.
> The containment script never touches the kiosk itself, so focusing it is fine.

The page hides the cursor (`cursor:none`) and never scrolls. Note the two
displays only share the top **600 px** of their edge (the main screen is taller),
so the mouse can only cross onto the Waveshare in that top band.

### Font

The panel renders in **DejaVu Sans** (installed by default on most Linux
distros). It's set as the first entry in the `--font` stack in `style.css`.
When editing any text that's baked into `background.png`, use **DejaVu Sans**
so the artwork and the live readouts match. To swap in a custom font, add an
`@font-face` in `style.css` and move it to the front of the `--font` stack.

### Colour, motion and thresholds

The panel is not just a text dump — a few behaviours are driven from the data:

- **Heat colour.** Every reading drifts from the panel cyan through amber to red
  as it approaches its limit. The ramps live in the `RAMP` table at the top of
  `app.js`, each as `[cool, warm, hot]` in that metric's own units
  (`cpuTemp: [58, 75, 88]` = plain cyan at 58 °C, full amber at 75, red at 88).
  Edit those numbers to match your own comfort levels; `CPU_POWER_MAX` /
  `GPU_POWER_MAX` next to them scale the power orbs.
- **Reactive orbs.** Each GIF sphere brightens with its metric's load and its
  magenta shifts toward red with heat. `app.js` only sets `--lvl` and `--heat`
  (both 0–1) per orb; the actual mapping is the `.sphere` rule in `style.css`,
  so how strong the effect looks is a stylesheet tweak.
- **Eased numbers.** Readings arrive once a second; readouts ease toward the new
  value on an animation frame instead of snapping. `TAU` in `app.js` sets how
  quickly (lower = snappier).
- **Auto-scaled rates.** Network and disk I/O pick their own unit (B/s → KB/s →
  MB/s → GB/s), so ordinary traffic no longer reads as a permanent `0.0 MB/s`.
  A genuinely idle rate is dimmed rather than shown at full brightness.
- **Stale guard.** If no reading arrives for 5 s the whole stage dims behind a
  veil and the status pill turns red, so a frozen snapshot is never mistaken
  for live data.

### Calibrating the layout

The background art carries all labels and gauge rings; everything on top is
absolutely positioned by percentage coordinates in the `CALIBRATION` block of
`style.css`. You can edit those values by hand, move the art in your Canva
template — or use the built-in **live tuner** in the running page.

### Live tuner

Keys (click the page once so it has focus):

| Key | Action |
|-----|--------|
| **`c`** | toggle calibrate mode — a green HUD appears top-left |
| **`g`** | toggle a 5% grid + centre line |
| **`Tab`** | select the next element (Shift+Tab = previous); pink outline = selected |
| **arrows** | move the selected element (hold **Shift** for bigger steps) |
| **`+` / `-`** | resize the selected sphere / icon |
| **`p`** | dump every element's current `left/top/width` to the console as pasteable CSS |

**Important — the tuner does NOT edit `style.css`.** It only sets inline styles
on the live page, so every change is **lost on reload**. It's a scratch pad for
finding the right numbers. To make them permanent:

1. Tune everything, then press **`p`**.
2. Open the browser console (F12 → Console) and copy the printed CSS block —
   each element is labeled with its real selector (`#cpu-usage { … }`,
   `.sphere.cpu-usage-orb { … }`, …).
3. Paste those lines into the matching rules in `style.css` (or hand them to
   Claude to bake in). They survive reloads once they're in the file.

Note: **each gauge is two separate elements** — the animated sphere
(`.sphere.*-orb`) and the number on top (`#cpu-usage`, etc.). Moving the sphere
does not move its number; align both, or align the spheres and snap each number
to its sphere's centre afterward.

The files are served with cache-busting (`?v=` on the CSS/JS links in
`index.html`), so a normal reload always pulls the latest. If a console dump
ever looks stale, hard-reload once with **Ctrl+Shift+R**.

## Verifying under load

```bash
curl -s localhost:8777/metrics | python3 -m json.tool   # real values, nulls only for ⚠️ items
stress-ng --cpu 0 --timeout 20s        # CPU % / temp move (power too if zenpower installed)
vkcube   # or glxgears / any game      # GPU usage / clock / temp / power move
dd if=/dev/zero of=~/big.tmp bs=1M count=4096 oflag=direct && rm ~/big.tmp   # drive + I/O
```
Watch the panel (or `curl .../metrics`) reflect the changes within ~1 s.

## Design alternatives

`designs/` holds eight candidate replacements for the production panel, each
pure HTML/CSS (no images, SVG or canvas) with JS only binding data:
`holo-hud`, `circuit-core`, `glass-core`, `neon-grid`, `tactical`, plus three
built for at-a-glance reading — `pulse` (rolling 2-minute history charts),
`verdict` (a plain-language headline of what's wrong and what the PC is
doing, with headroom-to-limit tiles) and `overdrive` (car-cluster needle
tachometers with warning telltales). The
production frontend is untouched; each design's `style.css` header explains
how it draws.

Compare them next to the original at
<http://localhost:8777/designs/index.html> (the bare `/designs/` URL 404s).
The **Data** buttons switch the alternatives between live readings and
synthetic feeds — **Load sweep** (idle → flat-out over 40 s), **Peak** (held
near maximum) and **Sensors missing** (every value null). Any design also
opens on its own, e.g. `designs/glass-core/index.html?demo=peak`.

All designs read data through `designs/shared/feed.js`, never their own
`EventSource`: Chrome allows six connections per host, so on the comparison
page the tiles share one stream from the parent page instead of each holding
a connection open.

To check the page end to end — every mode, every tile, network stalls,
console errors, unbound values, plus screenshots — run `/validate-designs` in
Claude Code, or the script directly:

```bash
python3 -I .claude/skills/validate-designs/validate.py --out /tmp/designs-validation
```
