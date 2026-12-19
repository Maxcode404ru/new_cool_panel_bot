import { NextResponse } from "next/server";
import { backupJsonProxy } from "@/lib/admin-backups-proxy";

export const dynamic = "force-dynamic";

const FIELDS = [
  "name",
  "endpoint",
  "bucket",
  "prefix",
  "region",
  "enabled",
  "retention_days",
  "access_key",
  "secret_key",
];

function storageId(value: string): number | null {
  if (!/^[1-9]\d*$/.test(value)) return null;
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) ? parsed : null;
}

export async function PATCH(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const id = storageId((await params).id);
  if (id === null) return NextResponse.json({ error: "backup_storage_not_found" }, { status: 404 });
  return backupJsonProxy(request, "PATCH", `/storages/${id}`, FIELDS);
}

export async function DELETE(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const id = storageId((await params).id);
  if (id === null) return NextResponse.json({ error: "backup_storage_not_found" }, { status: 404 });
  return backupJsonProxy(request, "DELETE", `/storages/${id}`);
}
