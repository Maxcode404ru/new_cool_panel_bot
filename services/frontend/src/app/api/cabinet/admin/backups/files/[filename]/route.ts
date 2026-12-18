import { backupDownloadProxy } from "@/lib/admin-backups-proxy";

export const dynamic = "force-dynamic";

export async function GET(request: Request, { params }: { params: Promise<{ filename: string }> }) {
  return backupDownloadProxy(request, "GET", (await params).filename);
}

export async function DELETE(request: Request, { params }: { params: Promise<{ filename: string }> }) {
  return backupDownloadProxy(request, "DELETE", (await params).filename);
}
