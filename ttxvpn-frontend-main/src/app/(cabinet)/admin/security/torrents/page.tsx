import { redirect } from "next/navigation";
import { SECURITY_PATH } from "@/lib/security-sections";

export default function LegacyTorrentsPage() {
  redirect(`${SECURITY_PATH}?section=torrents`);
}
