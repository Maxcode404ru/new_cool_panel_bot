export interface OrderedPaymentMethod {
  id: number;
}

export function movePaymentMethod<T extends OrderedPaymentMethod>(
  methods: readonly T[],
  sourceId: number,
  targetId: number,
): T[] {
  const sourceIndex = methods.findIndex((method) => method.id === sourceId);
  const targetIndex = methods.findIndex((method) => method.id === targetId);
  if (sourceIndex < 0 || targetIndex < 0 || sourceIndex === targetIndex) return [...methods];

  const next = [...methods];
  const [moved] = next.splice(sourceIndex, 1);
  next.splice(targetIndex, 0, moved);
  return next;
}

export function movePaymentMethodToPosition<T extends OrderedPaymentMethod>(
  methods: readonly T[],
  sourceId: number,
  targetPosition: number,
): T[] {
  const sourceIndex = methods.findIndex((method) => method.id === sourceId);
  if (sourceIndex < 0 || methods.length === 0 || !Number.isFinite(targetPosition)) return [...methods];

  const clampedPosition = Math.min(methods.length, Math.max(1, Math.trunc(targetPosition)));
  if (sourceIndex === clampedPosition - 1) return [...methods];

  const next = [...methods];
  const [moved] = next.splice(sourceIndex, 1);
  next.splice(clampedPosition - 1, 0, moved);
  return next;
}
