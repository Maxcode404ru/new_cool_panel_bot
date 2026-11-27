import argparse
import json
from pathlib import Path
import signal
import subprocess
import time


def sample(project: str) -> list[dict]:
    containers = subprocess.run(
        ["docker", "ps", "--filter", f"label=com.docker.compose.project={project}",
         "--format", "{{.ID}} {{.Names}}"],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    rows = []
    for container in containers:
        container_id, name = container.split(maxsplit=1)
        result = subprocess.run(
            ["docker", "exec", container_id, "cat", "/sys/fs/cgroup/cpu.stat",
             "/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory.peak"],
            capture_output=True, text=True,
        )
        if result.returncode:
            continue
        lines = result.stdout.splitlines()
        try:
            cpu = dict(line.split() for line in lines[:-2])
            rows.append({
                "at": time.time(), "container": name, "container_id": container_id,
                "cpu_seconds": int(cpu["usage_usec"]) / 1_000_000,
                "memory_current_bytes": int(lines[-2]),
                "memory_peak_bytes": int(lines[-1]),
            })
        except (KeyError, ValueError):
            continue
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", default="ttxvpn-performance")
    parser.add_argument("--duration", type=float, default=3600)
    parser.add_argument("--interval", type=float, default=2)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.duration <= 0 or args.interval <= 0:
        parser.error("duration and interval must be positive")
    root = Path(__file__).resolve().parents[2]
    output = args.output.resolve()
    if not output.is_relative_to(root):
        parser.error("output must be inside the project directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + args.duration

    def stop(*_args) -> None:
        nonlocal deadline
        deadline = time.monotonic()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    with output.open("a", encoding="utf-8") as target:
        while time.monotonic() < deadline:
            for row in sample(args.project):
                target.write(json.dumps(row) + "\n")
            target.flush()
            time.sleep(min(args.interval, max(deadline - time.monotonic(), 0)))


if __name__ == "__main__":
    main()
