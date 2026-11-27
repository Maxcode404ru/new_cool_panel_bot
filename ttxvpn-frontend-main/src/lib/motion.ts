import { cubicBezier, spring, type EasingParam } from "animejs";

// ── easing tokens ──

/** CSS `ease-out`: overlays, menus, panel and content swaps. */
export const EASE_OUT = cubicBezier(0, 0, 0.58, 1);

/** Page and block entry (`fadeUp`). */
export const EASE_FADE_UP = cubicBezier(0.16, 1, 0.3, 1);

/** Sliding selection highlights and the burger icon swap. */
export function selectionSpring(): EasingParam {
  return spring({ stiffness: 500, damping: 34, mass: 0.65 });
}

/** Animated checkout prices and counters. */
export function priceSpring(): EasingParam {
  return spring({ stiffness: 420, damping: 34, mass: 0.65 });
}

// ── transitions ──

export interface MotionTransition {
  /** Omitted for springs: anime.js derives it from the settling time. */
  duration?: number;
  ease: EasingParam;
}

/** Spring transitions are factories: an anime.js spring is stateful per animation. */
export type MotionTransitionParam = MotionTransition | (() => MotionTransition);

export function resolveTransition(transition: MotionTransitionParam): MotionTransition {
  return typeof transition === "function" ? transition() : transition;
}

export const FADE_UP = { distance: 20, duration: 600, ease: EASE_FADE_UP } as const;
/**
 * Stops hiding `[data-motion-enter]` content when the anime.js entry never
 * begins (stalled hydration, broken script): a page must not stay invisible
 * because an entrance animation is unavailable.
 */
export const FADE_UP_REVEAL_FALLBACK_MS = 2_000;
export const BACKDROP_TRANSITION: MotionTransition = { duration: 200, ease: EASE_OUT };
export const PANEL_TRANSITION: MotionTransition = { duration: 280, ease: EASE_OUT };
export const MENU_TRANSITION: MotionTransition = { duration: 220, ease: EASE_OUT };
export const SWAP_TRANSITION: MotionTransition = { duration: 200, ease: EASE_OUT };
export const SKELETON_FADE_TRANSITION: MotionTransition = { duration: 160, ease: EASE_OUT };
export const HINT_FADE_TRANSITION: MotionTransition = { duration: 150, ease: EASE_OUT };
export const SELECTION_TRANSITION = (): MotionTransition => ({ ease: selectionSpring() });

// ── states ──

export const FADE_HIDDEN = { opacity: 0 } as const;
export const FADE_VISIBLE = { opacity: 1 } as const;
