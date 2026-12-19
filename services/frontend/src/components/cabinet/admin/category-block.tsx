import Link from "next/link";
import { Card } from "@/components/ui/card";
import { AdminOverviewIcon, type AdminOverviewIconName } from "@/components/cabinet/admin/admin-overview-icon";

interface CategoryButton {
  href: string;
  label: string;
  indicator?: {
    count: number;
    label: string;
  };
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
            <span className="min-w-0 flex-1 truncate">{button.label}</span>
            {button.indicator && button.indicator.count > 0 && (
              <span className="inline-flex shrink-0 items-center gap-2">
                <span className="sr-only">{button.indicator.label}</span>
                <span
                  aria-hidden="true"
                  title={button.indicator.label}
                  className="inline-flex min-w-5 items-center justify-center rounded-full bg-accent-bright px-1.5 py-0.5 text-[10px] font-semibold leading-none text-white tabular-nums"
                >
                  {button.indicator.count > 99 ? "99+" : button.indicator.count}
                </span>
              </span>
            )}
          </Link>
        ))}
      </div>
    </Card>
  );
}
