"use client";

import {
  Children,
  createContext,
  isValidElement,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
  type ComponentPropsWithRef,
  type ReactElement,
  type ReactNode,
  type Ref,
  type RefObject,
} from "react";
import { animate, utils, type JSAnimation } from "animejs";
import { prefersReducedMotion } from "@/hooks/use-reduced-motion";
import { resolveTransition, type MotionTransitionParam } from "@/lib/motion";
import { reconcilePresence, type PresenceChild, type PresenceEntry, type PresenceMode } from "@/lib/presence";

// ── presence context ──

interface PresenceItemContextValue {
  isPresent: boolean;
  skipEnter: boolean;
  register: (id: string) => () => void;
  done: (id: string) => void;
}

const PresenceItemContext = createContext<PresenceItemContextValue | null>(null);

interface PresenceItemProps {
  entryKey: string;
  isPresent: boolean;
  skipEnter: boolean;
  onExitComplete: (key: string) => void;
  children: ReactNode;
}

function PresenceItem({ entryKey, isPresent, skipEnter, onExitComplete, children }: PresenceItemProps) {
  const registered = useRef(new Set<string>());
  const finished = useRef(new Set<string>());
  const presentRef = useRef(isPresent);
  const [initialSkipEnter] = useState(skipEnter);

  const check = useCallback(() => {
    if (presentRef.current) return;
    for (const id of registered.current) {
      if (!finished.current.has(id)) return;
    }
    onExitComplete(entryKey);
  }, [entryKey, onExitComplete]);

  const register = useCallback(
    (id: string) => {
      registered.current.add(id);
      return () => {
        registered.current.delete(id);
        finished.current.delete(id);
        check();
      };
    },
    [check]
  );

  const done = useCallback(
    (id: string) => {
      finished.current.add(id);
      check();
    },
    [check]
  );

  useLayoutEffect(() => {
    presentRef.current = isPresent;
    if (isPresent) finished.current.clear();
    else check();
  }, [isPresent, check]);

  const value = useMemo(
    () => ({ isPresent, skipEnter: initialSkipEnter, register, done }),
    [isPresent, initialSkipEnter, register, done]
  );

  return <PresenceItemContext.Provider value={value}>{children}</PresenceItemContext.Provider>;
}

function presenceChildren(children: ReactNode): PresenceChild<ReactElement>[] {
  return Children.toArray(children)
    .filter(isValidElement)
    .map((element) => ({ key: String(element.key), element }));
}

interface PresenceProps {
  children: ReactNode;
  /** `false` skips the enter animation of children rendered with the wrapper. */
  initial?: boolean;
  /** `wait` mounts a new child only after the previous one has exited. */
  mode?: PresenceMode;
}

/**
 * Keeps removed keyed children mounted until every `usePresence()` consumer
 * inside them reports its exit animation as finished.
 */
export function Presence({ children, initial = true, mode = "sync" }: PresenceProps) {
  const [, rerender] = useReducer((count: number) => count + 1, 0);
  const renderedRef = useRef<PresenceEntry<ReactElement>[]>([]);
  const exitedRef = useRef(new Set<string>());
  const firstRenderRef = useRef(true);

  const rendered = reconcilePresence(renderedRef.current, presenceChildren(children), mode, exitedRef.current);
  const skipEnter = firstRenderRef.current && !initial;

  useLayoutEffect(() => {
    firstRenderRef.current = false;
    renderedRef.current = rendered;
    const keys = new Set(rendered.map((entry) => entry.key));
    for (const key of exitedRef.current) {
      if (!keys.has(key) || rendered.some((entry) => entry.key === key && entry.present)) exitedRef.current.delete(key);
    }
  });

  // A child rendered again before this re-render stays present: reconciliation
  // prefers current children over `exited`, and the effect above drops the key.
  const onExitComplete = useCallback((key: string) => {
    if (exitedRef.current.has(key)) return;
    exitedRef.current.add(key);
    rerender();
  }, []);

  return (
    <>
      {rendered.map((entry) => (
        <PresenceItem
          key={entry.key}
          entryKey={entry.key}
          isPresent={entry.present}
          skipEnter={skipEnter}
          onExitComplete={onExitComplete}
        >
          {entry.element}
        </PresenceItem>
      ))}
    </>
  );
}

/** Presence state of the nearest `Presence` child; always present outside one. */
export function usePresence(): { isPresent: boolean; skipEnter: boolean; safeToRemove: () => void } {
  const context = useContext(PresenceItemContext);
  const id = useId();
  const register = context?.register;
  const done = context?.done;

  useLayoutEffect(() => register?.(id), [register, id]);

  const safeToRemove = useCallback(() => done?.(id), [done, id]);

  return { isPresent: context?.isPresent ?? true, skipEnter: context?.skipEnter ?? false, safeToRemove };
}

// ── presence animation ──

export interface MotionState {
  opacity?: number;
  x?: number | string;
  y?: number | string;
  rotate?: number;
  scale?: number;
  backdropFilter?: string;
}

const TRANSFORM_KEYS = ["x", "y", "rotate", "scale"] as const;

function isNeutralTransform(state: MotionState): boolean {
  return TRANSFORM_KEYS.every((key) => {
    const value = state[key];
    if (value === undefined) return true;
    return key === "scale" ? value === 1 : value === 0 || value === "0%" || value === "0px";
  });
}

function withoutTransforms(state: MotionState): MotionState {
  const { opacity, backdropFilter } = state;
  return { ...(opacity !== undefined ? { opacity } : {}), ...(backdropFilter !== undefined ? { backdropFilter } : {}) };
}

/** Removes inline values that equal the natural style so no transform layer stays behind. */
export function clearRestingStyles(element: HTMLElement, state: MotionState) {
  if (state.opacity === 1) element.style.removeProperty("opacity");
  if (isNeutralTransform(state)) element.style.removeProperty("transform");
}

export type ReducedMotionBehavior = "instant" | "opacity";

export interface PresenceAnimationOptions {
  from: MotionState;
  to: MotionState;
  exit?: MotionState;
  transition: MotionTransitionParam;
  /** Defaults to `transition`; a short exit keeps `wait` mode swaps quick. */
  exitTransition?: MotionTransitionParam;
  /** `instant` skips enter and exit; `opacity` keeps the fade without transforms. */
  reducedMotion?: ReducedMotionBehavior;
}

function timingOf(transition: MotionTransitionParam) {
  const { duration, ease } = resolveTransition(transition);
  return { ...(duration !== undefined ? { duration } : {}), ease };
}

/** Enter/exit animation of one element driven by anime.js and `Presence`. */
export function usePresenceAnimation(ref: RefObject<HTMLElement | null>, options: PresenceAnimationOptions) {
  const { isPresent, skipEnter, safeToRemove } = usePresence();
  const optionsRef = useRef(options);
  const animationRef = useRef<JSAnimation | null>(null);
  const enteredRef = useRef(false);

  useLayoutEffect(() => {
    optionsRef.current = options;
  });

  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) {
      if (!isPresent) safeToRemove();
      return;
    }

    const { from, to, exit = from, transition, exitTransition = transition, reducedMotion = "instant" } = optionsRef.current;
    const reduced = prefersReducedMotion();
    animationRef.current?.cancel();
    animationRef.current = null;

    if (!isPresent) {
      if (reduced && reducedMotion === "instant") {
        safeToRemove();
        return;
      }
      animationRef.current = animate(element, {
        ...(reduced ? withoutTransforms(exit) : exit),
        ...timingOf(exitTransition),
        onComplete: () => safeToRemove(),
      });
      return;
    }

    if (!enteredRef.current) {
      enteredRef.current = true;
      if (skipEnter || (reduced && reducedMotion === "instant")) {
        utils.set(element, { ...to });
        clearRestingStyles(element, to);
        return;
      }
      utils.set(element, { ...(reduced ? withoutTransforms(from) : from) });
    }

    animationRef.current = animate(element, {
      ...(reduced ? withoutTransforms(to) : to),
      ...timingOf(transition),
      onComplete: () => clearRestingStyles(element, to),
    });
  }, [isPresent, ref, safeToRemove, skipEnter]);

  useEffect(() => () => {
    animationRef.current?.cancel();
  }, []);
}

// ── reveal element ──

type RevealTag = "div" | "span" | "article";

export interface RevealProps extends Omit<ComponentPropsWithRef<"div">, "ref">, PresenceAnimationOptions {
  as?: RevealTag;
  ref?: Ref<HTMLDivElement>;
}

function assignRef<T>(ref: Ref<T> | undefined, value: T) {
  if (typeof ref === "function") ref(value);
  else if (ref) ref.current = value;
}

/** An element that animates in on mount and out before `Presence` removes it. */
export function Reveal({ as = "div", ref, from, to, exit, transition, exitTransition, reducedMotion, ...props }: RevealProps) {
  const Tag = as as "div";
  const innerRef = useRef<HTMLDivElement | null>(null);
  const setRef = useCallback(
    (node: HTMLDivElement | null) => {
      innerRef.current = node;
      assignRef(ref, node);
    },
    [ref]
  );

  usePresenceAnimation(innerRef, { from, to, exit, transition, exitTransition, reducedMotion });

  return <Tag ref={setRef} {...props} />;
}
