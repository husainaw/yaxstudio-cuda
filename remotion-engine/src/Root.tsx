import React from "react";
import { Composition } from "remotion";
import manifest from "./manifest.json";
import { YaxStudioVideo } from "./YaxStudioVideo";

export const RemotionRoot: React.FC = () => {
  const fps = manifest.fps || 30;
  const titleFrames = Math.round((manifest.title_duration || 2.2) * fps);
  const overlapFrames = Math.round(0.6 * fps);
  const shotsFrames = manifest.shots.reduce(
    (acc: number, s: { duration: number }) => acc + Math.round(s.duration * fps) - overlapFrames,
    0
  );
  const totalFrames = Math.max(fps * 3, titleFrames + shotsFrames + overlapFrames);

  return (
    <Composition
      id="YaxStudioVideo"
      component={YaxStudioVideo}
      durationInFrames={totalFrames}
      fps={fps}
      width={manifest.width || 1080}
      height={manifest.height || 1920}
    />
  );
};
