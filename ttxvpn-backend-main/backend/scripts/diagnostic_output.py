from __future__ import annotations

import argparse
from pathlib import Path


def output_path(value: str) -> Path:
    backend_root = Path(__file__).resolve().parents[1]
    project_root = backend_root.parent if backend_root.name == "backend" else backend_root
    output = Path(value).resolve()
    if not output.is_relative_to(project_root) or output == project_root:
        raise argparse.ArgumentTypeError("output must be a file inside the project directory")
    if output.is_relative_to(project_root / ".dev"):
        raise argparse.ArgumentTypeError("output cannot be placed in the removed development directory")
    return output


def write_result(payload: str, output: Path | None) -> None:
    if output is None:
        print(payload, end="")
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(payload, encoding="utf-8")
