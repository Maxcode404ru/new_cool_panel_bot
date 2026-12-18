"""Create encrypted recovery archives without exposing passwords in argv."""

import os
import subprocess
import tempfile
from pathlib import Path


class ArchiveCreationError(Exception):
    """The archive was not published; callers may safely report this error."""


def create_encrypted_archive(source: Path, destination: Path, password: str, level: int) -> None:
    """Publish an AES-256 7z archive with encrypted headers after successful creation.

    The source is a private staging directory. A single password line is passed
    over stdin, never through argv or the environment. The temporary encrypted
    archive resides on the destination filesystem for an atomic rename.
    """
    if not password or "\n" in password or "\r" in password or "\0" in password:
        raise ValueError("invalid_archive_password")
    if not 0 <= level <= 9:
        raise ValueError("invalid_compression_level")
    if not source.is_dir() or source.is_symlink():
        raise ValueError("invalid_archive_source")
    if destination.exists() or destination.is_symlink():
        raise ValueError("archive_already_exists")

    with tempfile.TemporaryDirectory(prefix=".archive-", dir=destination.parent) as temp:
        staged = Path(temp) / "backup.7z"
        try:
            result = subprocess.run(
                ["7z", "a", "-t7z", "-mhe=on", "-p", f"-mx={level}", str(staged), "."],
                cwd=source,
                input=(password + "\n").encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3600,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ArchiveCreationError("archive_creation_failed") from exc
        if result.returncode != 0 or not staged.is_file():
            raise ArchiveCreationError("archive_creation_failed")
        try:
            verified = subprocess.run(
                ["7z", "t", str(staged)], input=(password + "\n").encode("utf-8"),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3600, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ArchiveCreationError("archive_verification_failed") from exc
        if verified.returncode != 0:
            raise ArchiveCreationError("archive_verification_failed")
        os.chmod(staged, 0o600)
        # A hard link refuses to overwrite an existing backup, even if another
        # process published the same name after the check above.
        try:
            os.link(staged, destination, follow_symlinks=False)
        except OSError as exc:
            raise ArchiveCreationError("archive_publish_failed") from exc
