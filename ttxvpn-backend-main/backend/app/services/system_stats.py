from pathlib import Path

import psutil

INSTALLATION_PROBE_PATH = "/run/backend-installation-probe"
MOUNTINFO_PATH = Path("/proc/self/mountinfo")


def installation_disk_usage() -> tuple[int | None, int | None]:
    try:
        with MOUNTINFO_PATH.open() as mounts:
            for line in mounts:
                entry, separator, filesystem = line.partition(" - ")
                fields = entry.split()
                if (
                    separator
                    and len(fields) >= 6
                    and len(filesystem.split()) >= 3
                    and fields[4] == INSTALLATION_PROBE_PATH
                    and "ro" in fields[5].split(",")
                ):
                    break
            else:
                return None, None

        if not Path(INSTALLATION_PROBE_PATH).is_file():
            return None, None
        usage = psutil.disk_usage(INSTALLATION_PROBE_PATH)
        if any(type(value) is not int or value < 0 for value in (usage.total, usage.used, usage.free)):
            return None, None
        if usage.total == 0 or usage.used + usage.free > usage.total:
            return None, None
        return usage.used, usage.free
    except (OSError, ValueError):
        return None, None
