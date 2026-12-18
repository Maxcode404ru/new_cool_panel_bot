from datetime import datetime, timedelta, timezone

import pytest

from app.services.backup_storage import StorageTarget, iter_managed_objects, object_filename, object_key, prune


@pytest.fixture
def target():
    return StorageTarget("https://s3.invalid", "example", "backups", "test", "access", "secret", "a" * 32)


def test_target_representation_does_not_expose_credentials(target):
    assert "access" not in repr(target)
    assert "secret" not in repr(target)


def test_legacy_s3_backups_are_accessible_only_at_the_original_prefix(target):
    filename = "database_030000_23112026.zip"
    key = object_key(target, filename)
    assert key == "backups/" + filename
    assert object_filename(target, key) == filename
    assert object_filename(target, "backups/other/" + filename) is None


def test_s3_namespaces_isolate_installations(target):
    filename = "recovery_20261201T040000Z_" + "a" * 32 + ".7z"
    other = StorageTarget(target.endpoint, target.bucket, target.prefix, target.region,
                          target.access_key, target.secret_key, "b" * 32)
    assert object_key(target, filename) != object_key(other, filename)
    assert object_filename(target, object_key(other, filename)) is None


@pytest.mark.parametrize("name", ["../recovery.7z", "notes.txt", "recovery_20260101T000000Z_a.7z"])
def test_s3_names_cannot_escape_managed_namespace(target, name):
    with pytest.raises(ValueError):
        object_key(target, name)


def test_s3_retention_only_deletes_old_owned_objects(target):
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    old_name = "recovery_20261201T040000Z_" + "a" * 32 + ".7z"
    new_name = "logs_20261210T000000Z_" + "b" * 32 + ".7z"
    old_key = object_key(target, old_name)

    class Client:
        deleted = []

        def get_paginator(self, operation):
            assert operation == "list_objects_v2"
            return self

        def paginate(self, **kwargs):
            return [{"Contents": [
                {"Key": old_key, "LastModified": now - timedelta(days=10)},
                {"Key": object_key(target, new_name), "LastModified": now - timedelta(days=1)},
                {"Key": "backups/managed-v1/other-service/file.7z", "LastModified": now - timedelta(days=99)},
            ]}]

        def delete_object(self, **kwargs):
            self.deleted.append(kwargs["Key"])

    client = Client()
    assert len(list(iter_managed_objects(client, target))) == 2
    assert prune(client, target, 0, now) == 0
    assert prune(client, target, 3, now) == 1
    assert client.deleted == [old_key]
