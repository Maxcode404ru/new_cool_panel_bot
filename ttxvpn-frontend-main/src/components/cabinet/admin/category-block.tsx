import Link from "next/link";
import { Card } from "@/components/ui/card";
import { AdminOverviewIcon, type AdminOverviewIconName } from "@/components/cabinet/admin/admin-overview-icon";

interface CategoryButton {
  href: string;
  label: string;
}

interface CategoryBlockProps {
  icon: AdminOverviewIconName;
  heading: string;
  buttons: CategoryButton[];
}

export function CategoryBlock({ icon, heading, buttons }: CategoryBlockProps) {
  return (
    <Card>
      <div className="flex items-center gap-2 text-sm font-semibold mb-4">
        <AdminOverviewIcon name={icon} size={18} className="text-accent-bright" />
        {heading}
      </div>
      <div className="flex flex-col gap-2">
        {buttons.map((button) => (
          <Link
            key={button.href}
            href={button.href}
            className="flex items-center justify-between gap-2 px-3 py-2.5 rounded-lg text-sm border border-border hover:bg-muted hover:border-accent-mid transition-colors"
          >
            {button.label}
          </Link>
        ))}
      </div>
    </Card>
  );
}
