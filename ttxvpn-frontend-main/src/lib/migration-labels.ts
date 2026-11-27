
export function migrationErrorLabel(labels: Record<string, string>, code: string): string {
  const prefix = code.split(":")[0];
  return labels[`error_${code}`] ?? labels[`error_${prefix}`] ?? code;
}

export function migrationReasonLabel(labels: Record<string, string>, reason: string): string {
  const prefix = reason.split(":")[0];
  return labels[`reason_${reason}`] ?? labels[`reason_${prefix}`] ?? reason;
}

export function migrationWarningLabel(labels: Record<string, string>, code: string): string {
  const prefix = code.split(":")[0];
  return labels[`warning_${code}`] ?? labels[`warning_${prefix}`] ?? code;
}

export function migrationStatusLabel(labels: Record<string, string>, status: string): string {
  return labels[`status_${status}`] ?? status;
}
