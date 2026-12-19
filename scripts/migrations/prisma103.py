"""One-off Prisma 103 -> upstream 128. Run inside the new backend image."""
import asyncio
import os
from alembic.script import ScriptDirectory
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.ext.asyncio import create_async_engine

def require(ok, message):
    if not ok:
        raise RuntimeError(message)

def upgrade(conn):
    sql = conn.exec_driver_sql
    sql("SET LOCAL lock_timeout='5s'")
    sql("SET LOCAL search_path=public")
    sql("LOCK TABLE alembic_version, autopay_attempts IN ACCESS EXCLUSIVE MODE")
    scripts = ScriptDirectory(os.environ.get("RELEASE_MIGRATIONS", "alembic"))
    require(scripts.get_heads()==["128"], "Wrong release")
    require(sql("SELECT version_num FROM alembic_version").all()==[("103",)], "Expected 103")
    require(sql("SELECT to_regclass('admin_bot_runtime_settings') IS NULL").scalar(), "103 already applied")
    require(sql("""SELECT column_default LIKE '%Prisma VPN%' FROM information_schema.columns
        WHERE table_schema='public' AND table_name='project_branding' AND column_name='name'""").scalar(), "Unexpected branding")
    require(not sql("""SELECT 1 FROM autopay_attempts WHERE status IN
        ('charging','charged_pending_provision','autopay_reconciliation_required') LIMIT 1""").first(), "Resolve autopay first")
    ctx = MigrationContext.configure(conn, opts={"fn": lambda rev, ctx: scripts._upgrade_revs("128", rev)})
    with Operations.context(ctx):
        scripts.get_revision("103").module.upgrade()
        ctx.run_migrations()
    require(sql("SELECT version_num FROM alembic_version").scalar_one()=="128", "Wrong head")
    require(sql("SELECT count(*) FROM admin_bot_runtime_settings WHERE id=1").scalar()==1, "Missing settings")

async def main():
    engine=create_async_engine(os.environ["DATABASE_URL"], hide_parameters=True)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(upgrade)
        print("Committed 103 -> 128")
    finally:
        await engine.dispose()

if __name__=="__main__":
    asyncio.run(main())
