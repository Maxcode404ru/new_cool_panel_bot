#!/usr/bin/env python3
"""Fail-closed launcher for the isolated root-Compose test stack.

The root `docker-compose.yml` plus `compose.test.yml` is only safe with a
unique project name and the synthetic environment from `test-env.py`. This
wrapper enforces both, validates the fully resolved Compose manifest before
any container starts or stops, and refuses the live `ttxvpn` project, live
volumes/networks, host networking, the Docker socket and non-loopback ports.

Usage:
  python3 scripts/env/test-stack.py --project ttxvpn-test-<unique> check
  python3 scripts/env/test-stack.py --project ttxvpn-test-<unique> up
  python3 scripts/env/test-stack.py --project ttxvpn-test-<unique> down

`up` builds images with the host's build network and then runs the containers
on the internal test networks only. `down` removes resources only after every
existing container/volume/network carrying this project name passed the
ownership check; a global prune is never used.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILES = ("-f", "docker-compose.yml", "-f", "compose.test.yml")
PROJECT_RE = re.compile(r"^ttxvpn-(test|check|stage[0-9]+)[a-z0-9-]*$")
EXPECTED_SERVICES = {
    "postgres", "backend", "scheduler", "redis", "pgbackrest", "frontend", "bot",
}
# Checkout containment below rejects every other host path; these prefixes
# give a precise error for paths that are never a legitimate project mount.
FORBIDDEN_BIND_PREFIXES = (
    "/var/run/docker.sock", "/var/lib/docker", "/etc", "/run",
)


class InvalidStack(RuntimeError):
    pass


def validate_project(name: str) -> str:
    if not PROJECT_RE.match(name or ""):
        raise InvalidStack(
            "project must match ttxvpn-(test|check|stage<N>)[a-z0-9-]* and never be ttxvpn"
        )
    return name


def _network_name(network: dict | str) -> str:
    return network if isinstance(network, str) else str(network.get("name", ""))


def validate_manifest(manifest: dict, project: str, root: Path) -> None:
    """Reject a resolved Compose manifest that is not fully isolated."""
    if manifest.get("name") != project:
        raise InvalidStack("resolved project name differs from the requested one")
    services = manifest.get("services") or {}
    if set(services) != EXPECTED_SERVICES:
        raise InvalidStack(
            f"unexpected services: {sorted(set(services) ^ EXPECTED_SERVICES)}"
        )

    networks = manifest.get("networks") or {}
    if not networks:
        raise InvalidStack("the test stack must declare its own networks")
    for key, network in networks.items():
        if network.get("external"):
            raise InvalidStack(f"network {key} is external")
        if network.get("internal") is not True:
            raise InvalidStack(f"network {key} is not internal")
        if not _network_name(network).startswith(project):
            raise InvalidStack(f"network {key} is not owned by {project}")

    volumes = manifest.get("volumes") or {}
    for key, volume in volumes.items():
        if volume.get("external"):
            raise InvalidStack(f"volume {key} is external")
        if volume.get("driver_opts") or volume.get("device"):
            raise InvalidStack(f"volume {key} has host driver options")
        if not str(volume.get("name", "")).startswith(project):
            raise InvalidStack(f"volume {key} is not owned by {project}")

    addresses = set()
    for name, service in services.items():
        container = str(service.get("container_name", ""))
        if not container.startswith(f"{project}-"):
            raise InvalidStack(f"service {name} has a foreign container_name")
        addresses.add(container)

        network_mode = service.get("network_mode")
        if network_mode is not None:
            raise InvalidStack(f"service {name} uses network_mode {network_mode}")
        for field in ("privileged", "cap_add", "devices", "security_opt", "pid", "ipc", "uts",
                      "userns_mode"):
            if service.get(field):
                raise InvalidStack(f"service {name} sets {field}")
        service_networks = service.get("networks") or {}
        if not service_networks:
            raise InvalidStack(f"service {name} has no network")
        for key, network in service_networks.items():
            if key not in networks:
                raise InvalidStack(f"service {name} joins undeclared network {key}")
            aliases = (network or {}).get("aliases") or []
            if aliases and name not in aliases:
                raise InvalidStack(f"service {name} has unexpected network aliases")

        for port in service.get("ports") or []:
            host_ip = str(port.get("host_ip") or "")
            published = str(port.get("published") or "")
            if published not in {"", "0"}:
                raise InvalidStack(f"service {name} uses a fixed published port")
            if host_ip not in {"", "127.0.0.1"}:
                raise InvalidStack(f"service {name} publishes on non-loopback address")

        for mount in service.get("volumes") or []:
            mount_type = mount.get("type")
            if mount_type == "volume":
                source = str(mount.get("source", ""))
                if source not in volumes:
                    raise InvalidStack(f"service {name} mounts a foreign volume")
            elif mount_type == "bind":
                source = Path(str(mount.get("source", ""))).resolve()
                if str(source).startswith(FORBIDDEN_BIND_PREFIXES):
                    raise InvalidStack(f"service {name} binds a host system path")
                if root.resolve() not in (source, *source.parents):
                    raise InvalidStack(f"service {name} binds outside the checkout")
            elif mount_type == "tmpfs":
                continue
            else:
                raise InvalidStack(f"service {name} has unsupported mount {mount_type}")

    if len(addresses) != len(services):
        raise InvalidStack("container names are not unique")


def _compose(project: str, env_file: Path, *args: str) -> list[str]:
    return [
        "docker", "compose", "--project-name", project, "--env-file", str(env_file),
        *COMPOSE_FILES, *args,
    ]


def _run(command: list[str], capture: bool = False) -> str:
    result = subprocess.run(
        command, cwd=ROOT, check=False, text=True,
        stdout=subprocess.PIPE if capture else None,
    )
    if result.returncode != 0:
        raise InvalidStack(f"command failed ({result.returncode}): {' '.join(command[:4])}")
    return result.stdout or ""


def _synthetic_env() -> Path:
    descriptor, path = tempfile.mkstemp(prefix="ttxvpn-test-stack-", suffix=".env")
    os.close(descriptor)
    env_file = Path(path)
    env_file.chmod(0o600)
    env_file.write_text(
        _run([sys.executable, str(ROOT / "scripts/env/test-env.py")], capture=True),
        encoding="utf-8",
    )
    return env_file


def _resolved_manifest(project: str, env_file: Path) -> dict:
    output = _run(_compose(project, env_file, "config", "--format", "json"), capture=True)
    return json.loads(output)


def _check_owned_resources(project: str) -> None:
    for kind, listing, inspect in (
        (
            "container",
            ["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}"],
            "docker container inspect",
        ),
        (
            "volume",
            ["docker", "volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={project}"],
            "docker volume inspect",
        ),
        (
            "network",
            ["docker", "network", "ls", "-q", "--filter", f"label=com.docker.compose.project={project}"],
            "docker network inspect",
        ),
    ):
        names = _run(listing, capture=True).split()
        if not names:
            continue
        inspected = json.loads(_run([*inspect.split(), *names], capture=True))
        if isinstance(inspected, dict):
            inspected = [inspected]
        for item in inspected:
            labels = item.get("Labels") or (item.get("Config") or {}).get("Labels") or {}
            if labels.get("com.docker.compose.project") != project:
                raise InvalidStack(f"{kind} is not owned by {project}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", required=True)
    parser.add_argument("action", choices=("check", "up", "down"))
    args = parser.parse_args(argv)
    env_file = None
    try:
        project = validate_project(args.project)
        env_file = _synthetic_env()
        validate_manifest(_resolved_manifest(project, env_file), project, ROOT)
        if args.action == "check":
            print(f"check OK: {project} is isolated")
            return 0
        if args.action == "up":
            _run(_compose(project, env_file, "up", "-d", "--build"))
            return 0
        _check_owned_resources(project)
        _run(_compose(project, env_file, "down", "--volumes", "--rmi", "local"))
        return 0
    except InvalidStack as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        if env_file is not None:
            env_file.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
