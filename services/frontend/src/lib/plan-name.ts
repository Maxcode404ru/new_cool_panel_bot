/** Replace only a leading emoji label when a plan has its own icon. */
export function planDisplayName(name: string, hasIcon: boolean): string {
  if (!hasIcon) return name;
  const first = new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(name)[Symbol.iterator]().next().value?.segment;
  if (!first || !/\p{Extended_Pictographic}/u.test(first)) return name;
  const rest = name.slice(first.length).trimStart();
  return rest || name;
}
