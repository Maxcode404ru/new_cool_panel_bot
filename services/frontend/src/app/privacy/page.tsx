import type { Metadata } from "next";
import { buildLegalDocumentMetadata, renderLegalDocumentPage } from "@/components/public/legal-document";

export function generateMetadata(): Promise<Metadata> {
  return buildLegalDocumentMetadata("privacy", "/privacy");
}

export default async function PrivacyPage() {
  return renderLegalDocumentPage("privacy", "/privacy");
}
