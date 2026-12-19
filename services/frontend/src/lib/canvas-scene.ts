export interface CanvasSceneSize {
  width: number;
  height: number;
  dpr: number;
}

const MAX_DPR = 2;

function fitCanvas(canvas: HTMLCanvasElement, ctx: CanvasRenderingContext2D, width: number, height: number): CanvasSceneSize {
  const dpr = Math.min(window.devicePixelRatio || 1, MAX_DPR);
  const cssWidth = Math.max(1, width);
  const cssHeight = Math.max(1, height);

  canvas.width = Math.round(cssWidth * dpr);
  canvas.height = Math.round(cssHeight * dpr);
  canvas.style.width = `${cssWidth}px`;
  canvas.style.height = `${cssHeight}px`;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  return { width: cssWidth, height: cssHeight, dpr };
}

export function fitCanvasToViewport(canvas: HTMLCanvasElement, ctx: CanvasRenderingContext2D): CanvasSceneSize {
  return fitCanvas(canvas, ctx, window.innerWidth, window.innerHeight);
}

export function fitCanvasToParent(canvas: HTMLCanvasElement, ctx: CanvasRenderingContext2D): CanvasSceneSize {
  const rect = canvas.parentElement?.getBoundingClientRect();
  return fitCanvas(canvas, ctx, rect?.width ?? window.innerWidth, rect?.height ?? window.innerHeight);
}
