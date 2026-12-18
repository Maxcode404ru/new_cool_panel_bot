import { redirect } from "next/navigation";

export default function S3StoragePage() {
  redirect("/admin/tools/backup?section=integration");
}
