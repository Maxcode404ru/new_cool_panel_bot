import pytest
from fastapi import HTTPException

from app.api.v1.admin_backup import (
    PolicyUpdate, StorageIn, StorageUpdate, create_storage, delete_storage,
    get_settings, update_settings, update_storage,
)
from app.api.v1.admin_integrations import AdminS3SettingsUpdate, update_admin_s3_settings
from app.api.v1.system import get_pitr_runtime_config
from app.config import settings
from app.models import ApplicationSecret, BackupSettings, BackupStorage


@pytest.fixture
async def policy(db):
    row = BackupSettings(id=1)
    db.add(row)
    await db.commit()
    return row


async def test_settings_and_storage_credentials_are_write_only(db, make_user, policy):
    actor = await make_user(telegram_id=910000007)
    session = {"user_id": actor.id}
    result = await update_settings(PolicyUpdate(database_time="05:30", local_retention_days=0,
                                               password="example-password"), db, session)
    assert result.database_time == "05:30"
    assert result.local_retention_days == 0
    assert result.password_configured is True
    assert not hasattr(result, "password")
    storage = await create_storage(StorageIn(name="primary", bucket="test-bucket", access_key="test-access",
                                             secret_key="test-secret"), db, session)
    assert storage.access_configured and storage.secret_configured
    assert not hasattr(storage, "access_key") and not hasattr(storage, "secret_key")
    with pytest.raises(HTTPException) as duplicate:
        await create_storage(StorageIn(name="duplicate", bucket="test-bucket", access_key="other",
                                       secret_key="other"), db, session)
    assert duplicate.value.status_code == 409 and duplicate.value.detail == "backup_storage_location_exists"
    secret = await db.get(ApplicationSecret, f"backup_s3_{storage.id}_secret")
    assert secret.ciphertext and "test-secret" not in secret.ciphertext
    updated = await update_storage(storage.id, StorageUpdate(retention_days=30), db, session)
    assert updated.retention_days == 30
    await delete_storage(storage.id, db, session)
    assert await db.get(ApplicationSecret, f"backup_s3_{storage.id}_secret") is None


async def test_password_storage_and_pitr_switch_guard(db, make_user, policy, monkeypatch):
    actor = await make_user(telegram_id=910000008)
    session = {"user_id": actor.id}
    await update_settings(PolicyUpdate(password="synthetic-password"), db, session)
    assert (await get_settings(db)).password_configured
    storage = await create_storage(StorageIn(name="test", bucket="test-bucket", access_key="access",
                                             secret_key="secret"), db, session)
    monkeypatch.setattr(settings, "pitr_enabled", True)
    with pytest.raises(HTTPException) as error:
        await update_settings(PolicyUpdate(pitr_storage_id=storage.id), db, session)
    assert error.value.status_code == 409


async def test_pitr_uses_selected_storage_and_legacy_edits_are_guarded(db, make_user, policy, monkeypatch):
    actor = await make_user(telegram_id=910000009)
    from app.services.secret_encryption import SecretCategory
    from app.services.secret_store import set_secret
    row = BackupStorage(name="Existing S3", endpoint="https://s3.invalid", bucket="old-bucket",
                        prefix="old", region="region", enabled=True, retention_days=0,
                        access_secret_name="s3_backup_access", secret_secret_name="s3_backup_secret")
    db.add(row)
    await db.flush()
    policy.pitr_storage_id = row.id
    await set_secret(db, "s3_backup_access", SecretCategory.STORAGE, "access")
    await set_secret(db, "s3_backup_secret", SecretCategory.STORAGE, "secret")
    await db.commit()
    config = await get_pitr_runtime_config(db)
    assert config.configured and config.s3_bucket == "old-bucket" and config.s3_access == "access"
    monkeypatch.setattr(settings, "pitr_enabled", True)
    with pytest.raises(HTTPException) as error:
        await update_admin_s3_settings(AdminS3SettingsUpdate(bucket="other"), db, {"user_id": actor.id})
    assert error.value.status_code == 409


async def test_backup_endpoints_require_admin_and_queue_only_with_password(
    client, make_user, cabinet_auth, policy, monkeypatch,
):
    from app.services import telegram_auth
    admin = await make_user(telegram_id=910000010)
    other = await make_user(telegram_id=910000011)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id)
    assert (await client.get("/api/admin/backups/settings")).status_code == 401
    assert (await client.get("/api/admin/backups/settings", headers=cabinet_auth(other))).status_code == 403
    headers = cabinet_auth(admin)
    assert (await client.post("/api/admin/backups/jobs", headers=headers)).status_code == 409
    response = await client.patch("/api/admin/backups/settings", headers=headers, json={"password": "synthetic-password"})
    assert response.status_code == 200 and response.json()["password_configured"] is True
    assert "password" not in response.json()
    too_long = "sensitive-marker-" * 100
    invalid = await client.patch("/api/admin/backups/settings", headers=headers, json={"password": too_long})
    assert invalid.status_code == 422 and too_long not in invalid.text
    job = await client.post("/api/admin/backups/jobs", headers=headers)
    assert job.status_code == 202 and job.json()["status"] == "queued"
    assert (await client.get(f"/api/admin/backups/jobs/{job.json()['id']}", headers=headers)).status_code == 200


async def test_local_file_api_lists_downloads_and_deletes_only_managed_files(
    client, make_user, cabinet_auth, policy, monkeypatch, tmp_path,
):
    from app.api.v1 import admin_backup
    from app.services import telegram_auth
    admin = await make_user(telegram_id=910000012)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id)
    monkeypatch.setattr(admin_backup, "_RECOVERY_DIR", str(tmp_path / "backups"))
    monkeypatch.setattr(admin_backup, "_LOG_ARCHIVE_DIR", str(tmp_path / "logs"))
    (tmp_path / "backups").mkdir()
    (tmp_path / "logs").mkdir()
    name = "recovery_20261201T040000Z_" + "a" * 32 + ".7z"
    (tmp_path / "backups" / name).write_bytes(b"synthetic")
    headers = cabinet_auth(admin)
    listing = await client.get("/api/admin/backups/files", headers=headers)
    assert listing.status_code == 200 and listing.json()["items"][0]["filename"] == name
    downloaded = await client.get(f"/api/admin/backups/files/{name}", headers=headers)
    assert downloaded.status_code == 200 and downloaded.content == b"synthetic"
    assert (await client.get("/api/admin/backups/files/unrelated.txt", headers=headers)).status_code == 404
    assert (await client.delete(f"/api/admin/backups/files/{name}", headers=headers)).status_code == 204
    assert not (tmp_path / "backups" / name).exists()
