"use client";

import { useEffect, useState } from "react";
import { formatNewsDateTime } from "@/lib/format";

interface LocalizedNewsTimestampProps {
  iso: string;
}

export function LocalizedNewsTimestamp({ iso }: LocalizedNewsTimestampProps) {
  const [formatted, setFormatted] = useState(() => formatNewsDateTime(iso));

  useEffect(() => {
    setFormatted(formatNewsDateTime(iso));
  }, [iso]);

  return (
    <time dateTime={iso} suppressHydrationWarning>
      {formatted}
    </time>
  );
}
