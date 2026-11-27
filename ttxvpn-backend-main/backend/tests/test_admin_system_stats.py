from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.api.v1 import admin_stats
from app.config import settings
from app.services import system_stats


def _mountinfo_line(
    mount_id,
    mount_point,
    *,
    device="8:1",
    options="ro",
    filesystem="ext4",
    source="/dev/host-disk",
):
    return (
        f"{mount_id} 1 {device} / {mount_point} {options} "
        f"- {filesystem} {source} {options}"
    )


def _configure_probe(tmp_path, monkeypatch, mountinfo, *, probe_kind="file"):
    probe = tmp_path / "installation-probe"
    if probe_kind == "file":
        probe.write_text("probe")
    elif probe_kind == "directory":
        probe.mkdir()
    mountinfo_path = tmp_path / "mountinfo"
    mountinfo_path.write_text(mountinfo.replace("{probe}", str(probe)))
    monkeypatch.setattr(system_stats, "INSTALLATION_PROBE_PATH", str(probe))
    monkeypatch.setattr(system_stats, "MOUNTINFO_PATH", mountinfo_path)
    return probe


def _usage(total, used, free):
    return SimpleNamespace(total=total, used=used, free=free)


def test_installation_disk_usage_uses_exact_probe_mount(tmp_path, monkeypatch):
    probe_path = str(tmp_path / "installation-probe")
    probe = _configure_probe(
        tmp_path,
        monkeypatch,
        "\n".join(
            (
                _mountinfo_line(
                    1,
                    "/",
                    device="0:1",
                    options="rw",
                    filesystem="overlay",
                    source="overlay",
                ),
                _mountinfo_line(2, "/mnt/other-disk", device="8:2", source="/dev/other"),
                _mountinfo_line(3, "{probe}", device="8:3", source="/dev/installation"),
            )
        ),
    )
    calls = []

    def disk_usage(path):
        calls.append(path)
        return _usage(100, 35, 60)

    monkeypatch.setattr(system_stats.psutil, "disk_usage", disk_usage)

    assert probe.is_file()
    assert system_stats.installation_disk_usage() == (35, 60)
    assert calls == [probe_path]


def test_installation_disk_usage_accepts_probe_on_same_filesystem_as_root(tmp_path, monkeypatch):
    _configure_probe(
        tmp_path,
        monkeypatch,
        "\n".join(
            (
                _mountinfo_line(1, "/", device="8:1", source="/dev/root"),
                _mountinfo_line(2, "{probe}", device="8:1", source="/dev/root"),
            )
        ),
    )
    monkeypatch.setattr(system_stats.psutil, "disk_usage", lambda path: _usage(100, 40, 55))

    assert system_stats.installation_disk_usage() == (40, 55)


def test_installation_disk_usage_preserves_zero_free_space(tmp_path, monkeypatch):
    _configure_probe(
        tmp_path,
        monkeypatch,
        _mountinfo_line(1, "{probe}"),
    )
    monkeypatch.setattr(system_stats.psutil, "disk_usage", lambda path: _usage(100, 100, 0))

    assert system_stats.installation_disk_usage() == (100, 0)


@pytest.mark.parametrize(
    "mountinfo",
    [
        "",
        "not mountinfo",
        _mountinfo_line(1, "/mnt/other-disk"),
        _mountinfo_line(1, "{probe}", options="rw"),
        "36 1 8:1 / {probe} ro",
        "36 1 8:1 / {probe} ro - ext4",
    ],
    ids=[
        "empty",
        "malformed",
        "different-mountpoint",
        "read-write",
        "target-without-separator",
        "target-with-truncated-filesystem",
    ],
)
def test_installation_disk_usage_requires_exact_read_only_mount(
    tmp_path, monkeypatch, mountinfo
):
    _configure_probe(tmp_path, monkeypatch, mountinfo)

    def fail_disk_usage(path):
        pytest.fail("disk usage must not run without the expected mount")

    monkeypatch.setattr(system_stats.psutil, "disk_usage", fail_disk_usage)

    assert system_stats.installation_disk_usage() == (None, None)


@pytest.mark.parametrize(
    "probe_kind",
    ["absent", "directory"],
    ids=["absent", "directory"],
)
def test_installation_disk_usage_requires_probe_file(tmp_path, monkeypatch, probe_kind):
    _configure_probe(
        tmp_path,
        monkeypatch,
        _mountinfo_line(1, "{probe}"),
        probe_kind=probe_kind,
    )
    monkeypatch.setattr(
        system_stats.psutil,
        "disk_usage",
        lambda path: pytest.fail("disk usage must not run without a regular probe file"),
    )

    assert system_stats.installation_disk_usage() == (None, None)


@pytest.mark.parametrize(
    "error",
    [PermissionError("denied"), OSError("unavailable")],
    ids=["permission", "os-error"],
)
def test_installation_disk_usage_handles_mountinfo_read_errors(monkeypatch, error):
    class UnreadableMountInfo:
        def open(self):
            raise error

    monkeypatch.setattr(system_stats, "MOUNTINFO_PATH", UnreadableMountInfo())
    monkeypatch.setattr(
        system_stats.psutil,
        "disk_usage",
        lambda path: pytest.fail("disk usage must not run when mountinfo cannot be read"),
    )

    assert system_stats.installation_disk_usage() == (None, None)


@pytest.mark.parametrize(
    "error",
    [PermissionError("denied"), OSError("unavailable")],
    ids=["permission", "os-error"],
)
def test_installation_disk_usage_handles_probe_stat_errors(tmp_path, monkeypatch, error):
    _configure_probe(
        tmp_path,
        monkeypatch,
        _mountinfo_line(1, "{probe}"),
    )

    class UnstatablePath:
        def __init__(self, path):
            self.path = path

        def is_file(self):
            raise error

    monkeypatch.setattr(system_stats, "Path", UnstatablePath)
    monkeypatch.setattr(
        system_stats.psutil,
        "disk_usage",
        lambda path: pytest.fail("disk usage must not run when the probe cannot be stated"),
    )

    assert system_stats.installation_disk_usage() == (None, None)


@pytest.mark.parametrize(
    "error",
    [PermissionError("denied"), OSError("unavailable")],
    ids=["permission", "os-error"],
)
def test_installation_disk_usage_handles_disk_measurement_errors(tmp_path, monkeypatch, error):
    _configure_probe(
        tmp_path,
        monkeypatch,
        _mountinfo_line(1, "{probe}"),
    )

    def fail_disk_usage(path):
        raise error

    monkeypatch.setattr(system_stats.psutil, "disk_usage", fail_disk_usage)

    assert system_stats.installation_disk_usage() == (None, None)


@pytest.mark.parametrize(
    "usage",
    [
        _usage(-1, 0, 0),
        _usage(0, 0, 0),
        _usage(100, -1, 101),
        _usage(100, 100, -1),
        _usage(100, 101, 0),
        _usage(100, 0, 101),
        _usage(100, 70, 40),
        _usage(100, 50.0, 50),
        _usage(100, True, 0),
    ],
    ids=[
        "negative-total",
        "empty-total",
        "negative-used",
        "negative-free",
        "used-over-total",
        "free-over-total",
        "used-plus-free-over-total",
        "float-used",
        "boolean-used",
    ],
)
def test_installation_disk_usage_rejects_invalid_measurements(tmp_path, monkeypatch, usage):
    _configure_probe(
        tmp_path,
        monkeypatch,
        _mountinfo_line(1, "{probe}"),
    )
    monkeypatch.setattr(system_stats.psutil, "disk_usage", lambda path: usage)

    assert system_stats.installation_disk_usage() == (None, None)


@pytest.mark.asyncio
async def test_admin_system_stats_preserves_contract_and_auth(
    client, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=801030)
    ordinary = await make_user(telegram_id=801031)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    monkeypatch.setattr(
        admin_stats,
        "psutil",
        SimpleNamespace(
            cpu_percent=lambda **kwargs: 12.5,
            virtual_memory=lambda: SimpleNamespace(used=123, total=456),
            boot_time=lambda: 100.0,
        ),
    )
    monkeypatch.setattr(admin_stats, "time", SimpleNamespace(time=lambda: 1100.0))
    disk_measurements = iter(((700, 300), (None, None)))
    monkeypatch.setattr(admin_stats, "installation_disk_usage", lambda: next(disk_measurements))

    assert (await client.get("/api/admin/stats/system")).status_code == 401
    denied = await client.get(
        "/api/admin/stats/system",
        headers=cabinet_auth(ordinary),
    )
    assert denied.status_code == 403

    response = await client.get(
        "/api/admin/stats/system",
        headers=cabinet_auth(admin),
    )
    assert response.status_code == 200
    assert response.json() == {
        "cpu_percent": 12.5,
        "memory_used_bytes": 123,
        "memory_total_bytes": 456,
        "uptime_seconds": 1000,
        "disk_used_bytes": 700,
        "disk_free_bytes": 300,
    }

    unavailable = await client.get(
        "/api/admin/stats/system",
        headers=cabinet_auth(admin),
    )
    assert unavailable.status_code == 200
    assert unavailable.json() == {
        "cpu_percent": 12.5,
        "memory_used_bytes": 123,
        "memory_total_bytes": 456,
        "uptime_seconds": 1000,
        "disk_used_bytes": None,
        "disk_free_bytes": None,
    }


@pytest.mark.parametrize("field", ["disk_used_bytes", "disk_free_bytes"])
def test_admin_system_stats_disk_schema_is_nullable_and_nonnegative(field):
    property_schema = admin_stats.AdminSystemStats.model_json_schema()["properties"][field]
    assert any(
        branch.get("type") == "integer" and branch.get("minimum") == 0
        for branch in property_schema["anyOf"]
    )
    assert any(branch.get("type") == "null" for branch in property_schema["anyOf"])
    assert admin_stats.AdminSystemStats.model_validate(
        {
            "cpu_percent": 0,
            "memory_used_bytes": 1,
            "memory_total_bytes": 1,
            "uptime_seconds": 1,
            field: None,
        }
    )
    with pytest.raises(ValidationError):
        admin_stats.AdminSystemStats.model_validate(
            {
                "cpu_percent": 0,
                "memory_used_bytes": 1,
                "memory_total_bytes": 1,
                "uptime_seconds": 1,
                field: -1,
            }
        )
