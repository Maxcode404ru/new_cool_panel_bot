import type { Metadata } from "next";
import { buildLegalDocumentMetadata, renderLegalDocumentPage } from "@/components/public/legal-document";

export function generateMetadata(): Promise<Metadata> {
  return buildLegalDocumentMetadata("terms", "/terms");
}

export default async function TermsPage() {
  return renderLegalDocumentPage("terms", "/terms");
}
