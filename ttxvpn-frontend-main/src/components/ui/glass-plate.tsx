interface GlassPlateProps {
  className?: string;
}

export function GlassPlate({ className = "absolute inset-0 -z-10 h-full w-full" }: GlassPlateProps) {
  return (
    <div aria-hidden="true" className={`${className} glass-plate-fill pointer-events-none`} />
  );
}
