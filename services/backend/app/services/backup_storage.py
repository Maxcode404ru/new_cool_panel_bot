"""S3 operations restricted to the backup service's own object namespace."""

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import BinaryIO

import boto3
from boto3.s3.transfer import TransferConfig
from botocore.config import Config

_STAMP = r"\d{8}T\d{6}Z_[0-9a-f]{32}"
_S3_MULTIPART_THRESHOLD_BYTES = 8 * 1024 * 1024
_S3_MULTIPART_CHUNK_SIZE_BYTES = 8 * 1024 * 1024
_S3_UPLOAD_MAX_CONCURRENCY = 4
_NAME = re.compile(rf"(?:recovery_{_STAMP}\.7z|logs_{_STAMP}\.(?:7z|tar\.gz))", re.ASCII)
_LEGACY_DB = re.compile(r"database_\d{6}_\d{8}\.(?:sql(?:\.gz)?|zip)", re.ASCII)
_LEGACY_LOGS = re.compile(r"logs_(?:(?:backend|frontend|bot)_)?(?:\d{4}-\d{2}-\d{2}|\d{6}_\d{8})(?:_retry_[0-9a-f]{32})?\.tar\.gz", re.ASCII)


def backup_kind(filename: str) -> str:
    if _NAME.fullmatch(filename):
        return "recovery" if filename.startswith("recovery_") else "logs"
    if _LEGACY_DB.fullmatch(filename):
        return "recovery"
    if _LEGACY_LOGS.fullmatch(filename):
        return "logs"
    raise ValueError("invalid_backup_filename")


@dataclass(frozen=True)
class StorageTarget:
    endpoint: str | None
    bucket: str
    prefix: str
    region: str
    access_key: str = field(repr=False)
    secret_key: str = field(repr=False)
    namespace: str = ""


def managed_prefix(target: StorageTarget) -> str:
    if not re.fullmatch(r"[0-9a-f]{32}", target.namespace, re.ASCII):
        raise ValueError("invalid_backup_namespace")
    return root_prefix(target) + "managed-v1/" + target.namespace + "/"


def root_prefix(target: StorageTarget) -> str:
    return f"{target.prefix.strip('/')}/" if target.prefix.strip('/') else ""


def object_key(target: StorageTarget, filename: str) -> str:
    backup_kind(filename)
    prefix = managed_prefix(target) if _NAME.fullmatch(filename) else root_prefix(target)
    return prefix + filename


def object_filename(target: StorageTarget, key: str) -> str | None:
    for prefix in (managed_prefix(target), root_prefix(target)):
        if not key.startswith(prefix):
            continue
        name = key[len(prefix):]
        try:
            if object_key(target, name) == key:
                return name
        except ValueError:
            pass
    return None


def make_client(target: StorageTarget, *, total_max_attempts: int = 3):
    return boto3.client(
        "s3", endpoint_url=target.endpoint or None, region_name=target.region,
        aws_access_key_id=target.access_key, aws_secret_access_key=target.secret_key,
        config=Config(
            connect_timeout=10, read_timeout=60,
            retries={"total_max_attempts": total_max_attempts},
        ),
    )


def iter_managed_objects(client, target: StorageTarget):
    prefix = managed_prefix(target)
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=target.bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            key = item["Key"]
            if key.startswith(prefix) and _NAME.fullmatch(key[len(prefix):]):
                yield item


def upload(client, target: StorageTarget, path: Path) -> None:
    if not _NAME.fullmatch(path.name):
        raise ValueError("invalid_backup_filename")
    client.upload_file(
        str(path), target.bucket, object_key(target, path.name),
        Config=TransferConfig(
            multipart_threshold=_S3_MULTIPART_THRESHOLD_BYTES,
            multipart_chunksize=_S3_MULTIPART_CHUNK_SIZE_BYTES,
            max_concurrency=_S3_UPLOAD_MAX_CONCURRENCY,
        ),
    )


def download(client, target: StorageTarget, filename: str, output: BinaryIO) -> None:
    client.download_fileobj(target.bucket, object_key(target, filename), output)


def delete(client, target: StorageTarget, filename: str) -> None:
    client.delete_object(Bucket=target.bucket, Key=object_key(target, filename))


def prune(client, target: StorageTarget, retention_days: int, now: datetime | None = None) -> int:
    if retention_days <= 0:
        return 0
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=retention_days)
    count = 0
    for item in iter_managed_objects(client, target):
        if item["LastModified"] < cutoff:
            client.delete_object(Bucket=target.bucket, Key=item["Key"])
            count += 1
    return count
