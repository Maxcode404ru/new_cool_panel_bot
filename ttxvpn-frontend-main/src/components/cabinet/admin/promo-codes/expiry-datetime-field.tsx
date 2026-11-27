"use client";

interface ExpiryDatetimeFieldProps {
  value: string;
  onChange: (iso: string) => void;
  timeLabel: string;
  dateLabel: string;
}

function toDateInputValue(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function toTimeInputValue(d: Date): string {
  const h = String(d.getHours()).padStart(2, "0");
  const min = String(d.getMinutes()).padStart(2, "0");
  return `${h}:${min}`;
}

export function ExpiryDatetimeField({ value, onChange, timeLabel, dateLabel }: ExpiryDatetimeFieldProps) {
  const parsed = value ? new Date(value) : null;
  const valid = parsed !== null && !Number.isNaN(parsed.getTime());
  const dateStr = valid ? toDateInputValue(parsed) : "";
  const timeStr = valid ? toTimeInputValue(parsed) : "";

  function update(nextDate: string, nextTime: string) {
    if (!nextDate || !nextTime) {
      onChange("");
      return;
    }
    const next = new Date(`${nextDate}T${nextTime}:00`);
    if (Number.isNaN(next.getTime())) {
      onChange("");
      return;
    }
    onChange(next.toISOString());
  }

  const inputClass =
    "bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid";

  return (
    <div className="flex items-center gap-2">
      <div>
        <label className="text-xs text-muted-foreground block mb-1">{timeLabel}</label>
        <input type="time" value={timeStr} onChange={(e) => update(dateStr, e.target.value)} className={inputClass} />
      </div>
      <span className="text-muted-foreground mt-5">|</span>
      <div>
        <label className="text-xs text-muted-foreground block mb-1">{dateLabel}</label>
        <input type="date" value={dateStr} onChange={(e) => update(e.target.value, timeStr)} className={inputClass} />
      </div>
    </div>
  );
}
