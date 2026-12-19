# Hardware health verification

These are isolated screenshots using fixtures. The GPU reset, fan fault,
temperatures, historical counters and comparisons are examples. No fault
was induced. No service, hardware control or display mode was changed.

| Native Pulse at 1024 × 600 | Before | After |
|---|---|---|
| Normal | ![Before](before-healthy.png) | ![After](after-healthy.png) |
| Warm CPU and simulated fan2 fault | ![Before](before-warning.png) | ![After](after-warning.png) |

[Missing readings and long drive name](after-missing.png) ·
[Overview](overview.png) · [Temperatures](temperatures.png) ·
[Storage](storage.png) · [Cooling](cooling.png) · [Power](power.png) ·
[Events](events.png)

## Checks

* Temperature history survived reopening SQLite, both rollup boundaries and
  an outage. The seeded chart shows an 86°C spike with 74% CPU load.
* Session maxima retained the peak after cooldown. The reset action cleared
  only session state. The collector rejected a replay.
* Paired hotspot difference passed 85 − 65 = 20°C and absent or inverted
  sensor fixtures. Cooling includes a sustained comparison.
* Cached UDisks data was available on all four drives. The 970 EVO Plus
  returned 9,864 log entries and zero media errors at inspection. No
  historical change was inferred from the initial observation. Synthetic
  increases, stale readings, replacement and reset were exercised.
* NCT6798 fan2 and fan5 reported RPM. Physical roles remain unconfirmed.
  Warning tests used an explicitly enabled simulated channel.
* Power compared 35 W and 34 W in seeded idle windows. The real two-screen
  measurement did not qualify as idle. No personal idle baseline was inferred.
* The journal classifier accepted fault fixtures and rejected discovery and
  firewall messages. The dashboard acknowledged a seeded GPU reset.
* Timed heat tests covered dwell, recovery, cooldown, gaps and immediate
  critical escalation. Live panel feedback retained its two-reading rule.

## Performance

Two consecutive 90-second windows after 8 s startup, live sysfs, two
enabled DRM outputs, separate loopback port and temporary state directory.
Native Pulse rendered at 1024 × 600 with Qt offscreen. The isolated collector
had no dashboard client. CPU is process time divided by elapsed time, PSS is
the mean of 18 samples at 5 s intervals. Counts include the new journal
follower and exclude the compositor, unrelated processes and existing services.
Baseline code came from the original checkout at 815478b. The second run used
the journal streaming revision. These short measurements cannot establish
long-term overhead or isolate effects on gaming frame time.

| Measurement | Before | After |
|---|---:|---:|
| Collector CPU, % of one logical core | 0.655 | 0.766 |
| Viewer CPU, % of one logical core | 0.766 | 0.655 |
| Journal follower CPU, % | — | 0.000 |
| Combined PSS, decimal MB | 46.76 | 62.24 |
| Mean reported GPU watts | 55.34 | 55.57 |
| Mean sample interval, s | 1.000 | 1.000 |
| Longest interval, s | 1.0013 | 1.0002 |
| Collector write characters, bytes | 0 | 16,480 |
| Extra background browsers | 0 | 0 |

An earlier 10-second polling approach used 5.24% of a core for the collector
and its children. The single follower replaced it. No missed samples in
either final 98-reading trace. SQLite including WAL and shared memory took
111,056 bytes after startup and one minute flush. Write characters are
logical writes, not physical NAND writes. The temporary filesystem reported
zero physical bytes. Startup and rollover bursts will differ.

A full synthetic SQLite population with 7 days of minutes, 83 days of
quarters and 640 days of hours used 364.43 MB of telemetry and 22.80 MB of
idle data. It used 19 load-banded series occupying 3, 5 and 8 bands per
bucket respectively, plus their unfiltered rows, five other series and 20
distinct idle wattages per bucket. Allow about 4.2 MB for normal WAL and
shared memory, for roughly 392 MB before lifetime records. Allow another
1.9 MB per year at four daily snapshots and one incident per day at 1 KB
each including indexes. This is a projection. More bands, long-lived SQLite
readers, higher wattage diversity or many incidents can exceed 500 MB.

A repeat after the writer and SMART checks were refined measured 62.36 MB
combined PSS, 1.433% of one core, 54.89 W GPU and a maximum interval of
1.0002 seconds. That is +15.60 MB and +0.011 percentage points over the
same baseline. The database, WAL and shared memory totaled 115,176 bytes.
The collector wrote another 16,480 logical bytes over the measured window.

The existing Chrome validator passed nine designs in four modes with zero
failures and zero warnings. Separate Chrome checks exercised the six dashboard
views, 70–79% CPU filter, fan selector, reset and acknowledgment. The SQLite
examples ran against the seeded database. A direct query and the dashboard
agreed on the spike, idle medians and 18 GB written per simulated NVMe drive.
In a separate loopback test, committed CPU sample count grew from one to six
after the last viewer disconnected and a test flush was requested.

## Sensitivity to idle power variation

The histogram retains the collector's 0.1 W precision. With 20, 60 and
150 distinct reported values in every minute, quarter-hour and hour,
respectively, an additional full-population test used 99.82 MB of idle rows.
That puts the estimate at 468.45 MB including telemetry and typical WAL
overhead, before lifetime records. Raising hourly diversity to 300 used
177.06 MB of idle rows, or about 546 MB total. This stress scenario exceeds
the disk target. Real occupancy depends on qualifying idle time and variation.
The collector preserves precision and retention in both cases.

## Review checks

The two review regressions have deterministic tests. A recovered ordinary
temperature warning leaves the panel, while a critical temperature or hardware
fault remains until acknowledged and cleared. A backward clock adjustment
resets pending duration and admits fresh readings immediately. Old payloads
remain rejected. Retention uses elapsed boot time as an upper bound on the
wall clock during the run, to limit accidental expiry after a forward step.

In a temporary SQLite database, an immediate write lock made history report
unavailable while sampling continued. Releasing it and flushing recovered all
90 pending simulated journal events. After acknowledgment, another 1,024
matching events reopened the group, with 1,114 total occurrences and no
queue drops. The local journal follower exited when its output pipe closed.

Fable 5.2 confirmed both fixes in a focused second review, ran the 30-test
suite and reported no blockers. The post-review 90-second repeat used
62.58 MB combined PSS and 1.455% of one logical core, or +15.83 MB and
+0.033 percentage points relative to the original baseline. The GPU reported
56.62 W on average. Maximum sample interval was 1.0002 s. Logical writes
were 16,480 bytes and final SQLite footprint including auxiliary files
was 106,936 bytes. SQLite integrity check passed with all four SMART records.

Three limits remain. A backward clock correction of five seconds or less
can skip readings until timestamps advance again. After larger corrections
SMART history still waits for a newer source timestamp. If SQLite is
unavailable, an active fault can clear from the panel on recovery before its
pending incident commits. The history warning indicates degraded storage.
