import { notFound, permanentRedirect } from "next/navigation";
import { parsePositiveIntegerId } from "@/lib/route-params";

interface LegacyNewsItemPageProps {
  params: Promise<{ id: string }>;
}

export default async function LegacyNewsItemPage({ params }: LegacyNewsItemPageProps) {
  const { id } = await params;
  const parsed = parsePositiveIntegerId(id);
  if (parsed === null) notFound();
  permanentRedirect(`/news/${parsed}`);
}
