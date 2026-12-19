/** Omitting sort_order lets the backend append new or moved locations. */
export function adminLocationInput(squadId: string, name: string, countryCode: string) {
  return { squad_id: squadId, name, country_code: countryCode };
}
