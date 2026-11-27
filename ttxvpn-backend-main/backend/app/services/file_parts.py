import hashlib
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

_HASH_CHUNK_BYTES = 1024 * 1024


@dataclass(frozen=True)
class FilePart:
    index: int
    total: int
    offset: int
    length: int
    filename: str


def plan_parts(path: Path, part_bytes: int) -> list[FilePart]:
    if part_bytes <= 0:
        raise ValueError("part_bytes must be positive")
    size = path.stat().st_size
    if size <= part_bytes:
        return [FilePart(index=1, total=1, offset=0, length=size, filename=path.name)]
    total = math.ceil(size / part_bytes)
    return [
        FilePart(
            index=number,
            total=total,
            offset=(number - 1) * part_bytes,
            length=min(part_bytes, size - (number - 1) * part_bytes),
            filename=f"{path.name}.part{number:03d}",
        )
        for number in range(1, total + 1)
    ]


class BoundedFileReader:
    def __init__(self, handle: BinaryIO, offset: int, length: int) -> None:
        self._handle = handle
        self._offset = offset
        self._length = length
        self._position = 0

    def read(self, size: int | None = -1) -> bytes:
        remaining = self._length - self._position
        if remaining <= 0:
            return b""
        if size is None or size < 0 or size > remaining:
            size = remaining
        self._handle.seek(self._offset + self._position)
        chunk = self._handle.read(size)
        self._position += len(chunk)
        return chunk

    def tell(self) -> int:
        return self._position

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        if whence == os.SEEK_SET:
            target = offset
        elif whence == os.SEEK_CUR:
            target = self._position + offset
        elif whence == os.SEEK_END:
            target = self._length + offset
        else:
            raise ValueError(f"unsupported whence: {whence}")
        self._position = max(0, min(target, self._length))
        return self._position


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()
