const ERROR_NUMBER_PATTERN = /^E\d{4}$/;

// A symbol key keeps the wrapper recognizable even when Turbopack puts this
// module (and the backend client) in more than one server chunk.
const ERROR_DETAIL_BOX = Symbol.for("twentur.backendErrorDetail");

interface ErrorDetailBox {
  value: unknown;
  errorNumber: string;
}

type BoxedErrorDetail = {
  [ERROR_DETAIL_BOX]: ErrorDetailBox;
};

export function readErrorNumber(headers: Pick<Headers, "get">): string | null {
  const value = headers.get("x-error-number")?.trim();
  return value && ERROR_NUMBER_PATTERN.test(value) ? value : null;
}

/** Carries the response error number next to the parsed detail. */
export function boxErrorDetail(
  detail: unknown,
  headers: Pick<Headers, "get">,
): unknown {
  const errorNumber = readErrorNumber(headers);
  if (!errorNumber) return detail;
  return { [ERROR_DETAIL_BOX]: { value: detail, errorNumber } } satisfies BoxedErrorDetail;
}

/** Restores the detail and extracts the number without changing caller-visible data. */
export function unboxErrorDetail(detail: unknown): {
  detail: unknown;
  errorNumber: string | null;
} {
  if (detail && typeof detail === "object" && ERROR_DETAIL_BOX in detail) {
    const box = (detail as BoxedErrorDetail)[ERROR_DETAIL_BOX];
    return { detail: box.value, errorNumber: box.errorNumber };
  }
  return { detail, errorNumber: null };
}
