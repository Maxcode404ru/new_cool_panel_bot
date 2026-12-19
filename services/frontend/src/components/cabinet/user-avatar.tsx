"use client";

import { useState } from "react";

interface UserAvatarProps {
  photoUrl: string | null | undefined;
  initial: string;
}

/**
 * Profile avatar: the Telegram profile photo, falling back to the name
 * initial when the photo is absent or fails to load. Decorative — the name
 * stands next to it, so both variants stay aria-hidden.
 */
export function UserAvatar({ photoUrl, initial }: UserAvatarProps) {
  const [failed, setFailed] = useState(false);
  const src = failed ? null : photoUrl;

  if (!src) {
    return (
      <div
        aria-hidden="true"
        className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full border border-accent/30 bg-accent/15 text-base leading-none font-semibold text-accent-bright"
      >
        <span className="block translate-y-[0.5px]">{initial}</span>
      </div>
    );
  }

  return (
    <img
      src={src}
      alt=""
      width={48}
      height={48}
      aria-hidden="true"
      className="h-12 w-12 shrink-0 rounded-full border border-accent/30 object-cover"
      onError={() => setFailed(true)}
    />
  );
}
