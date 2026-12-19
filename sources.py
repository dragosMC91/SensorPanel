"""Optional, unprivileged sources. Never pass through journal text or D-Bus paths."""

import hashlib
import json
import re
import subprocess
import time

UD = "org.freedesktop.UDisks2"
NVME = UD + ".NVMe.Controller"
ATA = UD + ".Drive.Ata"
ATTRS = (
    "avail_spare",
    "spare_thresh",
    "percent_used",
    "total_data_written",
    "unsafe_shutdowns",
    "media_errors",
    "num_err_log_entries",
)


def identity(model, serial):
    return hashlib.sha256(
        f"{model.upper().strip()}:{serial.strip()}".encode()
    ).hexdigest()[:20]


def smart_record(interfaces, attributes, now, max_age):
    nv = NVME in interfaces
    props = interfaces.get(NVME if nv else ATA, {})
    ts = int(props.get("SmartUpdated", 0))
    data = {}
    if nv:
        if "SmartCriticalWarning" in props:
            data["critical"] = [str(x) for x in props["SmartCriticalWarning"]]
        data.update({k: int(attributes[k]) for k in ATTRS if k in attributes})
    elif props.get("SmartSupported") and props.get("SmartEnabled"):
        if "SmartFailing" in props:
            data["failing"] = bool(props["SmartFailing"])
        for name, key in (
            ("bad_sectors", "SmartNumBadSectors"),
            ("failed", "SmartNumAttributesFailing"),
            ("past_failed", "SmartNumAttributesFailedInThePast"),
        ):
            if props.get(key, -1) >= 0:
                data[name] = int(props[key])
    status = (
        "unsupported"
        if not data or not ts
        else ("stale" if not 0 <= now - ts <= max_age else "current")
    )
    return dict(
        updated=ts,
        status=status,
        data=data if ts else {},
        kind="NVMe" if nv else "SATA",
    )


def smart(config):
    import dbus

    bus = dbus.SystemBus()
    root = bus.get_object(UD, "/org/freedesktop/UDisks2", introspect=False)
    objects = dbus.Interface(
        root, "org.freedesktop.DBus.ObjectManager"
    ).GetManagedObjects(timeout=5)
    results = {}
    for path, interfaces in objects.items():
        drive = interfaces.get(UD + ".Drive", {})
        model = str(drive.get("Model", ""))
        slot = next(
            (s for s in config["drives"] if s["match"].upper() in model.upper()), None
        )
        serial = str(drive.get("Serial") or drive.get("WWN") or "")
        if not slot or not serial:
            continue
        attributes = {}
        if NVME in interfaces:
            try:
                proxy = bus.get_object(UD, path, introspect=False)
                attributes = dbus.Interface(proxy, NVME).SmartGetAttributes(
                    dbus.Dictionary(
                        {"auth.no_user_interaction": dbus.Boolean(True)}, signature="sv"
                    ),
                    timeout=5,
                )
            except dbus.DBusException:
                pass
        record = smart_record(
            interfaces,
            attributes,
            time.time(),
            config.get("health", {}).get("smart_stale", 7200),
        )
        if NVME in interfaces and record["status"] == "current" and not attributes:
            record["status"] = "partial"
        record["label"] = slot["label"]
        results[identity(model, serial)] = record
    return results


def classify(entry):
    msg = entry.get("MESSAGE")
    if not isinstance(msg, str) or not msg or "IN=" in msg:
        return
    msg = msg[:1024].lower()
    if entry.get("_COMM") == "smartd":
        if re.search(
            r"failed smart|smart.*failing|smart.*failure|pending sectors|offline uncorrectable",
            msg,
        ):
            disk = re.search(r"/dev/(sd[a-z]+|nvme\d+(?:n\d+)?)\b", msg)
            return (
                disk[1] if disk else "Disk",
                "SMART warning",
                "Inspect SMART and verify backups.",
            )
    elif entry.get("_TRANSPORT") == "kernel":
        if re.search(
            "machine check (?:events logged|exception(?! support))|mce:.*hardware error",
            msg,
        ):
            return (
                "CPU",
                "Machine check",
                "Review machine check details and temperatures.",
            )
        if re.search(
            r"uncorrect(?:able|ed).*memory|edac.*\bue\b|memory.*uncorrect(?:able|ed)",
            msg,
        ):
            return "RAM", "Uncorrectable memory error", "Check ECC reports and backups."
        if re.search("amdgpu.*gpu reset (?:begin|failed)|gpu reset required", msg):
            return "GPU", "GPU reset", "Check driver logs and GPU temperatures."
        disk = re.search(r"i/o error.*?dev (sd[a-z]+|nvme\d+n\d+|dm-\d+)", msg)
        if disk:
            return (
                disk[1],
                "Block I/O error",
                "Check backups, SMART and storage connections.",
            )


def kernel_visible():
    """Check for a readable boot entry without requesting its message."""
    probe = subprocess.run(
        [
            "journalctl",
            "--no-pager",
            "-q",
            "-k",
            "-n",
            "1",
            "-o",
            "json",
            "--output-fields=__REALTIME_TIMESTAMP",
        ],
        capture_output=True,
        timeout=5,
        check=True,
    )
    return bool(probe.stdout.strip())


def journal():
    # A single follower avoids repeatedly walking journal indexes. Start at
    # the tail on each launch so a reconnect cannot replay old notifications.
    with subprocess.Popen(
        [
            "journalctl",
            "--no-pager",
            "-f",
            "-n",
            "0",
            "-o",
            "json",
            "--output-fields=MESSAGE,_COMM,_TRANSPORT",
            "_TRANSPORT=kernel",
            "+",
            "_COMM=smartd",
        ],
        stdout=subprocess.PIPE,
    ) as proc:
        try:
            yield None
            for line in proc.stdout:
                item = json.loads(line)
                event = classify(item)
                if event:
                    yield int(item["__REALTIME_TIMESTAMP"]) / 1e6, *event
        finally:
            proc.terminate()
