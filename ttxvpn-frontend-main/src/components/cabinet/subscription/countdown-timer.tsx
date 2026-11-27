"use client";

import { useEffect, useState } from "react";

interface CountdownTimerProps {
  expiresAt: string;
  dayLabel: string;
}

function pad(n: number): string {
  return String(n).padStart(2, "0");
}

function diffParts(ms: number) {
  const totalSeconds = Math.max(0, Math.floor(ms / 1000));
  return {
    days: Math.floor(totalSeconds / 86400),
    hours: Math.floor((totalSeconds % 86400) / 3600),
    minutes: Math.floor((totalSeconds % 3600) / 60),
    seconds: totalSeconds % 60,
  };
}

export function CountdownTimer({ expiresAt, dayLabel }: CountdownTimerProps) {
  const [remainingMs, setRemainingMs] = useState<number | null>(null);

  useEffect(() => {
    function tick() {
      setRemainingMs(new Date(expiresAt).getTime() - Date.now());
    }
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [expiresAt]);

  if (remainingMs === null) {
    return <span className="font-mono">—:—:—</span>;
  }

  const { days, hours, minutes, seconds } = diffParts(remainingMs);
  const clock = `${pad(hours)}:${pad(minutes)}:${pad(seconds)}`;

  return (
    <span className="font-mono">
      {days >= 1 ? `${days} ${dayLabel} ${clock}` : clock}
    </span>
  );
}
