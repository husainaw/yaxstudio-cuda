import React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";

interface InkParticlesProps {
  seed?: number;
  accentHex?: string;
  count?: number;
}

function seededRand(seed: number): number {
  const x = Math.sin(seed * 12.9898 + 78.233) * 43758.5453;
  return x - Math.floor(x);
}

export const InkParticles: React.FC<InkParticlesProps> = ({
  seed = 1,
  accentHex = "#E5B95C",
  count = 16,
}) => {
  const frame = useCurrentFrame();
  const { width, height, fps } = useVideoConfig();
  const t = frame / fps;

  const particles = React.useMemo(() => {
    return Array.from({ length: count }).map((_, i) => {
      const s = seed * 100 + i;
      const isForeground = i % 4 === 0;
      const isEmber = i % 3 === 0;
      return {
        x0: seededRand(s + 1) * width,
        y0: seededRand(s + 2) * height,
        vx: (seededRand(s + 3) - 0.35) * 42,
        vy: isEmber ? -(18 + seededRand(s + 4) * 35) : 22 + seededRand(s + 4) * 38,
        size: isForeground ? 14 + seededRand(s + 5) * 14 : 5 + seededRand(s + 5) * 7,
        rot0: seededRand(s + 6) * 360,
        vrot: (seededRand(s + 7) - 0.5) * 55,
        opacity: isForeground ? 0.45 : isEmber ? 0.65 : 0.55,
        blur: isForeground ? 4 : isEmber ? 1.5 : 0.6,
        isEmber,
      };
    });
  }, [count, height, seed, width]);

  return (
    <AbsoluteFill style={{ pointerEvents: "none", overflow: "hidden" }}>
      {particles.map((p, idx) => {
        const x = ((p.x0 + p.vx * t) % (width + 80) + (width + 80)) % (width + 80) - 40;
        const y = ((p.y0 + p.vy * t) % (height + 80) + (height + 80)) % (height + 80) - 40;
        const rot = p.rot0 + p.vrot * t;

        return (
          <div
            key={idx}
            style={{
              position: "absolute",
              left: x,
              top: y,
              width: p.size,
              height: p.isEmber ? p.size : p.size * 0.48,
              borderRadius: p.isEmber ? "50%" : "60% 40% 70% 30%",
              backgroundColor: p.isEmber ? accentHex : "#110F0E",
              boxShadow: p.isEmber ? `0 0 12px ${accentHex}` : "none",
              opacity: p.opacity,
              filter: `blur(${p.blur}px)`,
              transform: `rotate(${rot}deg)`,
            }}
          />
        );
      })}
    </AbsoluteFill>
  );
};
