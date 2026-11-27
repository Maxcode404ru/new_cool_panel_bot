import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminFaq, fetchAdminDocuments, fetchAdminInformationVisibility } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { FaqPanel } from "@/components/cabinet/admin/content-info/faq-panel";
import { DocumentsPanel } from "@/components/cabinet/admin/content-info/documents-panel";
import { InformationVisibilityPanel } from "@/components/cabinet/admin/content-info/information-visibility-panel";

export default async function ContentInfoPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_content_info;
  const titleT = getTranslations(lang).admin;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const [faq, documents, visibility] = await Promise.all([
    fetchAdminFaq(token).catch(handleAuthorizationError),
    fetchAdminDocuments(token).catch(handleAuthorizationError),
    fetchAdminInformationVisibility(token).catch(handleAuthorizationError),
  ]);

  return (
    <div className="space-y-8">
      <h1 className="text-2xl font-bold tracking-tight">{titleT.btn_info}</h1>

      <InformationVisibilityPanel initialVisibility={visibility} t={t} />

      <div>
        <h2 className="text-base font-semibold mb-3">{t.faq_heading}</h2>
        <FaqPanel faq={faq} t={t} />
      </div>

      <div>
        <h2 className="text-base font-semibold mb-3">{t.documents_heading}</h2>
        <DocumentsPanel documents={documents} lang={lang} t={t} />
      </div>
    </div>
  );
}
