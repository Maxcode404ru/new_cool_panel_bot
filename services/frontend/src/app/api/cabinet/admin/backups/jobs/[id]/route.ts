import { NextResponse } from "next/server";
import { backupJsonProxy } from "@/lib/admin-backups-proxy";

export const dynamic = "force-dynamic";

export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const id = (await params).id;
  if (!/^[A-Za-z0-9_-]{1,64}$/.test(id)) {
    return NextResponse.json({ error: "backup_job_not_found" }, { status: 404 });
  }
  return backupJsonProxy(request, "GET", `/jobs/${encodeURIComponent(id)}`);
}
