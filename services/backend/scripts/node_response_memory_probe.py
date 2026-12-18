from __future__ import annotations

import argparse
import json
import os
import resource
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from diagnostic_output import output_path, write_result

USER_COUNT = 100_000
REPEAT_COUNT = 3
RSS_SAMPLE_SECONDS = 0.005
LAST_SEEN = b"2026-10-21T00:00:00.000Z"


class ProcessSampler:
    def __init__(self) -> None:
        import psutil

        self._process = psutil.Process(os.getpid())
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.rss_start = 0
        self.rss_peak = 0
        self.cpu_start = 0.0
        self.cpu_end = 0.0

    def _sample(self) -> None:
        while not self._stop.is_set():
            try:
                self.rss_peak = max(self.rss_peak, self._process.memory_info().rss)
                times = self._process.cpu_times()
                self.cpu_end = times.user + times.system
            except Exception:
                pass
            self._stop.wait(RSS_SAMPLE_SECONDS)

    def start(self) -> None:
        self.rss_start = self._process.memory_info().rss
        self.rss_peak = self.rss_start
        times = self._process.cpu_times()
        self.cpu_start = times.user + times.system
        self.cpu_end = self.cpu_start
        self._thread = threading.Thread(target=self._sample, name="node-response-rss", daemon=True)
        self._thread.start()

    def stop(self) -> dict[str, int | float]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
        self.rss_peak = max(self.rss_peak, self._process.memory_info().rss)
        times = self._process.cpu_times()
        self.cpu_end = times.user + times.system
        return {
            "process_cpu_seconds": round(max(self.cpu_end - self.cpu_start, 0.0), 6),
            "process_rss_before_parse_bytes": int(self.rss_start),
            "process_rss_peak_sampled_bytes": int(self.rss_peak),
            "process_rss_parse_delta_bytes": int(max(self.rss_peak - self.rss_start, 0)),
            "rss_sample_interval_ms": int(RSS_SAMPLE_SECONDS * 1000),
        }


def _make_body() -> bytes:
    users = bytearray()
    for index in range(USER_COUNT):
        if index:
            users.extend(b",")
        users.extend(b'{"userId":')
        users.extend(str(900_000 + index).encode("ascii"))
        users.extend(b',"ips":[{"ip":"2001:db8::')
        users.extend(format(index + 1, "x").encode("ascii"))
        users.extend(b'","lastSeen":"')
        users.extend(LAST_SEEN)
        users.extend(b'"}]}')
    return (
        b'{"response":{"isCompleted":true,"isFailed":false,"result":{"success":true,"users":['
        + bytes(users)
        + b"]}}}"
    )


def _child() -> None:
    import httpx
    import psutil

    body = sys.stdin.buffer.read()
    response = httpx.Response(
        200,
        request=httpx.Request("GET", "http://synthetic.invalid/connections/by-node/mock-job"),
        headers={"content-type": "application/json"},
        content=body,
    )
    process = psutil.Process(os.getpid())
    rss_before = int(process.memory_info().rss)
    maxrss_before = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    sampler = ProcessSampler()
    sampler.start()
    started = time.perf_counter()
    decoded = response.json()["response"]
    parse_elapsed = time.perf_counter() - started
    resources = sampler.stop()
    maxrss_after = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    user_rows = decoded["result"]["users"]
    ip_count = sum(len(row.get("ips", [])) for row in user_rows)
    result = {
        "response_body_bytes": len(body),
        "parsed_user_count": len(user_rows),
        "parsed_ip_count": ip_count,
        "json_parse_elapsed_seconds": round(parse_elapsed, 6),
        "process_rss_before_parse_bytes": rss_before,
        "process_rss_peak_sampled_bytes": resources["process_rss_peak_sampled_bytes"],
        "process_rss_parse_delta_bytes": max(resources["process_rss_peak_sampled_bytes"] - rss_before, 0),
        "process_ru_maxrss_before_kib": maxrss_before,
        "process_ru_maxrss_after_kib": maxrss_after,
        "process_ru_maxrss_parse_delta_kib": max(maxrss_after - maxrss_before, 0),
        "process_cpu_seconds": resources["process_cpu_seconds"],
        "rss_sample_interval_ms": resources["rss_sample_interval_ms"],
        "raw_body_and_decoded_response_retained_until_measurement_end": bool(body and decoded),
    }
    sys.stdout.write(json.dumps(result, separators=(",", ":")) + "\n")


def _summary(repeats: list[dict[str, Any]]) -> dict[str, Any]:
    fields = (
        "json_parse_elapsed_seconds",
        "process_cpu_seconds",
        "process_rss_before_parse_bytes",
        "process_rss_peak_sampled_bytes",
        "process_rss_parse_delta_bytes",
        "process_ru_maxrss_parse_delta_kib",
    )
    summary: dict[str, Any] = {}
    for field in fields:
        values = [float(row[field]) for row in repeats]
        summary[field] = {
            "min": min(values),
            "median": statistics.median(values),
            "max": max(values),
        }
    return summary


def _run_repeats() -> dict[str, Any]:
    body = _make_body()
    repeats = []
    script_path = str(Path(__file__).resolve())
    for index in range(1, REPEAT_COUNT + 1):
        child = subprocess.run(
            [sys.executable, script_path, "--child"],
            input=body,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if child.returncode != 0:
            detail = child.stderr.decode("utf-8", errors="replace").strip().splitlines()
            message = detail[-1] if detail else "child process failed without an error message"
            raise SystemExit(f"memory probe repeat {index} failed: {message[:300]}")
        try:
            result = json.loads(child.stdout)
        except (ValueError, json.JSONDecodeError) as exc:
            raise SystemExit(f"memory probe repeat {index} returned invalid JSON: {type(exc).__name__}") from exc
        if result["parsed_user_count"] != USER_COUNT or result["parsed_ip_count"] != USER_COUNT:
            raise SystemExit(
                f"memory probe repeat {index} parsed unexpected counts: "
                f"users={result['parsed_user_count']}, ips={result['parsed_ip_count']}"
            )
        result["repeat"] = index
        result["response_body_bytes"] = len(body)
        result["parser"] = "httpx.Response.json()['response']"
        repeats.append(result)

    return {
        "format_version": 1,
        "fixture": {
            "kind": "synthetic_json",
            "users": USER_COUNT,
            "ips_per_user": 1,
            "ip_format": "IPv6 documentation prefix 2001:db8::/32",
            "response_shape": "response.result.users[].ips[]",
            "encoding": "UTF-8 JSON, uncompressed",
            "network_calls": 0,
            "database_calls": 0,
            "represents_a_real_node_response": False,
        },
        "method": {
            "repeats": REPEAT_COUNT,
            "child_process_per_repeat": True,
            "measurement": "RSS before parse and sampled peak while httpx Response.json() decodes; raw body and decoded object retained",
            "ru_maxrss_unit": "KiB on Linux",
        },
        "response_body_bytes": len(body),
        "repeats": repeats,
        "summary": _summary(repeats),
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Measure memory needed to parse one synthetic unpaginated node response.")
    parser.add_argument(
        "--output",
        type=output_path,
        help="write JSON to a file inside the project (default: stdout)",
    )
    return parser.parse_args()


def main() -> None:
    if sys.argv[1:] == ["--child"]:
        _child()
        return
    args = _parse_args()
    result = _run_repeats()
    payload = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    write_result(payload, args.output)


if __name__ == "__main__":
    main()
