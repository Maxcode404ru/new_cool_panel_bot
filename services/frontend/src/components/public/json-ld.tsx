interface JsonLdProps {
  data: Record<string, unknown> | Array<Record<string, unknown>>;
}

/** JSON-LD output with `<` escaped so backend text cannot close the script tag. */
export function JsonLd({ data }: JsonLdProps) {
  return (
    <script
      type="application/ld+json"
      dangerouslySetInnerHTML={{ __html: JSON.stringify(data).replace(/</g, "\\u003c") }}
    />
  );
}
