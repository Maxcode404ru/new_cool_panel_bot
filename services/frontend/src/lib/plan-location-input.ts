import type { AdminPlanLocationCategory, AdminPlanLocationCategoryInput } from "@/lib/api";

export function planLocationCategoriesInput(
  categories: AdminPlanLocationCategoryInput[],
  previous: AdminPlanLocationCategory[] = []
): AdminPlanLocationCategoryInput[] {
  const previousLocations = new Map(
    previous.flatMap((category) => category.locations.map((location) => [location.id, location] as const))
  );

  return categories.map((category) => ({
    name: category.name,
    locations: category.locations.map((location) => {
      const previousLocation = location.id === undefined ? undefined : previousLocations.get(location.id);
      const iconSourceChanged = location.icon_source_url !== previousLocation?.icon_source_url;

      return {
        ...(location.id === undefined ? {} : { id: location.id }),
        name: location.name,
        ...(iconSourceChanged ? { icon_source_url: location.icon_source_url ?? null } : {}),
      };
    }),
  }));
}

export function planLocationIconUrl(planId: number, locationId: number, iconRevision?: number | null): string {
  const path = `/api/cabinet/plans/${planId}/locations/${locationId}/icon`;
  return Number.isSafeInteger(iconRevision) && Number(iconRevision) > 0 ? `${path}?v=${iconRevision}` : path;
}
