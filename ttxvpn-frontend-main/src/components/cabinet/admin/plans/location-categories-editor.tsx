"use client";

import type { Translations } from "@/lib/i18n";
import type { AdminPlanLocationCategoryInput } from "@/lib/api";
import { PlanLocationIcon } from "@/components/cabinet/subscription/plan-location-icon";
import { buttonVariants } from "@/components/ui/button-variants";

interface LocationCategoriesEditorProps {
  planId?: number;
  categories: AdminPlanLocationCategoryInput[];
  t: Translations["admin_plans"];
  onChange: (categories: AdminPlanLocationCategoryInput[]) => void;
}

const FIELD_CLASS = "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid";

export function LocationCategoriesEditor({ planId, categories, t, onChange }: LocationCategoriesEditorProps) {
  function updateCategory(categoryIndex: number, update: (category: AdminPlanLocationCategoryInput) => AdminPlanLocationCategoryInput) {
    onChange(categories.map((category, index) => index === categoryIndex ? update(category) : category));
  }

  function updateLocation(
    categoryIndex: number,
    locationIndex: number,
    update: (location: AdminPlanLocationCategoryInput["locations"][number]) => AdminPlanLocationCategoryInput["locations"][number]
  ) {
    updateCategory(categoryIndex, (category) => ({
      ...category,
      locations: category.locations.map((location, index) => index === locationIndex ? update(location) : location),
    }));
  }

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold">{t.field_location_categories}</h3>
        <button
          type="button"
          className={buttonVariants({ variant: "secondary", size: "xs" })}
          onClick={() => onChange([...categories, { name: "", locations: [] }])}
        >
          {t.add_location_category}
        </button>
      </div>

      {categories.map((category, categoryIndex) => (
        <div key={categoryIndex} className="space-y-3 rounded-lg border border-border bg-background/40 p-4">
          <div className="flex items-center justify-between gap-3">
            <label htmlFor={`plan-location-category-${categoryIndex}`} className="text-xs text-muted-foreground">
              {t.field_location_category_name}
            </label>
            <button
              type="button"
              className={buttonVariants({ variant: "secondary", size: "xs" })}
              onClick={() => onChange(categories.filter((_, index) => index !== categoryIndex))}
            >
              {t.remove_location_category}
            </button>
          </div>
          <input
            id={`plan-location-category-${categoryIndex}`}
            type="text"
            required
            maxLength={64}
            value={category.name}
            onChange={(event) => updateCategory(categoryIndex, (current) => ({ ...current, name: event.target.value }))}
            placeholder={t.location_category_placeholder}
            className={FIELD_CLASS}
          />

          <div className="space-y-3">
            {category.locations.map((location, locationIndex) => (
              <div key={location.id ?? `${categoryIndex}-${locationIndex}`} className="rounded-lg border border-border/70 p-3">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)_auto] sm:items-end">
                  <div>
                    <label htmlFor={`plan-location-name-${categoryIndex}-${locationIndex}`} className="text-xs text-muted-foreground block mb-1.5">
                      {t.field_location_name}
                    </label>
                    <input
                      id={`plan-location-name-${categoryIndex}-${locationIndex}`}
                      type="text"
                      required
                      maxLength={128}
                      value={location.name}
                      onChange={(event) => updateLocation(categoryIndex, locationIndex, (current) => ({ ...current, name: event.target.value }))}
                      className={FIELD_CLASS}
                    />
                  </div>
                  <div>
                    <label htmlFor={`plan-location-icon-${categoryIndex}-${locationIndex}`} className="text-xs text-muted-foreground block mb-1.5">
                      {t.field_location_icon_url}
                    </label>
                    <input
                      id={`plan-location-icon-${categoryIndex}-${locationIndex}`}
                      type="url"
                      inputMode="url"
                      pattern="https://.*"
                      maxLength={2048}
                      value={location.icon_source_url ?? ""}
                      onChange={(event) => updateLocation(categoryIndex, locationIndex, (current) => ({
                        ...current,
                        icon_source_url: event.target.value.trim() || null,
                      }))}
                      placeholder="https://example.com/flag.webp"
                      className={FIELD_CLASS}
                    />
                  </div>
                  <button
                    type="button"
                    className={buttonVariants({ variant: "secondary", size: "xs" })}
                    onClick={() => updateCategory(categoryIndex, (current) => ({
                      ...current,
                      locations: current.locations.filter((_, index) => index !== locationIndex),
                    }))}
                  >
                    {t.remove_location}
                  </button>
                </div>
                <p className="text-xs text-muted-foreground mt-2">{t.location_icon_url_hint}</p>
                {planId && location.id && location.icon_revision && (
                  <div className="mt-2 flex items-center gap-2 text-xs text-muted-foreground">
                    <PlanLocationIcon
                      planId={planId}
                      locationId={location.id}
                      iconRevision={location.icon_revision}
                      alt=""
                    />
                    <span>{t.location_icon_preview}</span>
                  </div>
                )}
              </div>
            ))}
          </div>

          <button
            type="button"
            className={buttonVariants({ variant: "secondary", size: "xs" })}
            onClick={() => updateCategory(categoryIndex, (current) => ({
              ...current,
              locations: [...current.locations, { name: "", icon_source_url: null }],
            }))}
          >
            {t.add_location}
          </button>
        </div>
      ))}
    </section>
  );
}
