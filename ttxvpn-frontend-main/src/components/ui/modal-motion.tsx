"use client";

import type { ComponentPropsWithRef, ReactNode, Ref } from "react";
import { Presence, Reveal } from "@/components/ui/presence";
import { BACKDROP_TRANSITION, MENU_TRANSITION, PANEL_TRANSITION } from "@/lib/motion";

type AnimatedDivProps = Omit<ComponentPropsWithRef<"div">, "ref"> & { ref?: Ref<HTMLDivElement> };

export function ModalPresence({ children }: { children: ReactNode }) {
  return <Presence initial={false}>{children}</Presence>;
}

export function MenuPresence({ children }: { children: ReactNode }) {
  return <Presence initial={false}>{children}</Presence>;
}

const BACKDROP_HIDDEN = { opacity: 0, backdropFilter: "blur(0px)" };
const BACKDROP_VISIBLE = { opacity: 1, backdropFilter: "blur(2px)" };
const PANEL_HIDDEN = { opacity: 0, y: 12 };
const PANEL_VISIBLE = { opacity: 1, y: 0 };

export function ModalBackdrop(props: AnimatedDivProps) {
  return <Reveal {...props} from={BACKDROP_HIDDEN} to={BACKDROP_VISIBLE} transition={BACKDROP_TRANSITION} />;
}

export function ModalPanel(props: AnimatedDivProps) {
  return <Reveal {...props} from={PANEL_HIDDEN} to={PANEL_VISIBLE} transition={PANEL_TRANSITION} />;
}

/** Standard reveal for dropdowns and inline action menus; curtain mode is used by the mobile header. */
export function MenuReveal({ mode = "dropdown", ...props }: AnimatedDivProps & { mode?: "dropdown" | "curtain" }) {
  const hasBackdropBlur = typeof props.className === "string" && props.className.includes("backdrop-blur");
  const blurFrom = hasBackdropBlur ? { backdropFilter: "blur(0px)" } : {};
  const blurTo = hasBackdropBlur ? { backdropFilter: "blur(12px)" } : {};
  const hidden = mode === "curtain" ? { opacity: 0, y: "-100%" } : { opacity: 0, y: -6 };
  const visible = mode === "curtain" ? { opacity: 1, y: "0%" } : { opacity: 1, y: 0 };

  return (
    <Reveal
      {...props}
      from={{ ...hidden, ...blurFrom }}
      to={{ ...visible, ...blurTo }}
      transition={MENU_TRANSITION}
    />
  );
}
