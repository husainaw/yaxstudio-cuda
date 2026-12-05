import React from "react";
import {
  AbsoluteFill,
  Audio,
  Img,
  Sequence,
  Video,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import manifest from "./manifest.json";
import { InkParticles } from "./components/InkParticles";
import { KineticCaption } from "./components/KineticCaption";

interface ShotData {
  id: string;
  duration: number;
  camera: string;
  accent_color: string;
  vo_text: string;
  media_src: string | null;
  media_type: string;
  audio_src: string | null;
}

interface ManifestData {
  project_title: string;
  episode_label: string;
  visual_style?: string;
  paper_overlay?: boolean;
  enable_ink_particles?: boolean;
  vignette_opacity?: number;
  width: number;
  height: number;
  fps: number;
  subtitle_style?: "outline" | "box" | "none";
  subtitle_margin_v?: number;
  subtitle_font_size?: number;
  title_duration?: number;
  bgm_src?: string | null;
  shots: ShotData[];
}

const projectManifest = manifest as ManifestData;

function accentToHex(accent: string): string {
  const a = accent.toLowerCase();
  if (a.includes("crimson") || a.includes("red")) return "#E8564A";
  if (a.includes("jade") || a.includes("emerald") || a.includes("turquoise")) return "#4AD4B3";
  if (a.includes("indigo") || a.includes("blue")) return "#7DA4E8";
  return "#F6C96E";
}

const TitleCard: React.FC<{ title: string; episode: string; durationInFrames: number }> = ({
  title,
  episode,
  durationInFrames,
}) => {
  const frame = useCurrentFrame();
  const { width } = useVideoConfig();
  const opacity = interpolate(
    frame,
    [0, 16, durationInFrames - 14, durationInFrames],
    [0, 1, 1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
  );
  const scale = interpolate(frame, [0, durationInFrames], [0.96, 1.03]);
  const lineWidth = interpolate(frame, [6, 26], [0, Math.round(width * 0.28)], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill
      style={{
        backgroundColor: "#090808",
        justifyContent: "center",
        alignItems: "center",
        padding: "0 80px",
      }}
    >
      <div style={{ opacity, transform: `scale(${scale})`, textAlign: "center" }}>
        <div
          style={{
            fontFamily: "Georgia, 'DejaVu Serif', serif",
            fontSize: Math.max(42, Math.round(width / 19)),
            fontWeight: 700,
            color: "#F4EFE4",
            letterSpacing: "1.5px",
            lineHeight: 1.25,
          }}
        >
          {title}
        </div>
        <div
          style={{
            width: lineWidth,
            height: 3,
            background: "linear-gradient(90deg, transparent, #D8B064, transparent)",
            margin: "26px auto",
          }}
        />
        <div
          style={{
            fontFamily: "Georgia, 'DejaVu Serif', serif",
            fontSize: Math.max(26, Math.round(width / 32)),
            color: "#C9BDA6",
            letterSpacing: "4px",
            textTransform: "uppercase",
          }}
        >
          {episode}
        </div>
      </div>
    </AbsoluteFill>
  );
};

const ShuimoShot: React.FC<{ shot: ShotData; index: number; durationInFrames: number }> = ({
  shot,
  index,
  durationInFrames,
}) => {
  const frame = useCurrentFrame();
  const progress = frame / Math.max(1, durationInFrames);

  let scale = 1.04;
  let tx = 0;
  let ty = 0;

  if (shot.media_type === "image") {
    switch (shot.camera) {
      case "slow_dolly_in":
        scale = interpolate(progress, [0, 1], [1.0, 1.13]);
        break;
      case "slow_dolly_out":
        scale = interpolate(progress, [0, 1], [1.14, 1.01]);
        break;
      case "lateral_pan_right":
        scale = 1.11;
        tx = interpolate(progress, [0, 1], [-35, 35]);
        break;
      case "lateral_pan_left":
        scale = 1.11;
        tx = interpolate(progress, [0, 1], [35, -35]);
        break;
      case "dramatic_push_eyes":
        scale = interpolate(progress, [0, 1], [1.0, 1.18]);
        ty = interpolate(progress, [0, 1], [0, 28]);
        break;
      default:
        scale = interpolate(progress, [0, 1], [1.0, 1.09]);
    }
  }

  // Organic Ink-Bleed fade-in / fade-out
  const fade = interpolate(
    frame,
    [0, 16, Math.max(17, durationInFrames - 16), durationInFrames],
    [0, 1, 1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
  );

  const accentHex = accentToHex(shot.accent_color || "warm gold");
  const visualStyle = projectManifest.visual_style || "shuimo_ink_wash";
  const enableInkParticles =
    projectManifest.enable_ink_particles ??
    (visualStyle === "shuimo_ink_wash" || visualStyle === "anime_metaphor");
  const vignetteOpacity = projectManifest.vignette_opacity ?? 0.58;

  return (
    <AbsoluteFill style={{ backgroundColor: "#0B0A09", opacity: fade }}>
      <AbsoluteFill
        style={{
          transform: `scale(${scale}) translate3d(${tx}px, ${ty}px, 0)`,
        }}
      >
        {shot.media_src && shot.media_type === "video" ? (
          <Video
            src={staticFile(shot.media_src)}
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
            muted
          />
        ) : shot.media_src ? (
          <Img
            src={staticFile(shot.media_src)}
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
          />
        ) : null}
      </AbsoluteFill>

      {/* Style-aware vignette (subtle on clean 3D/sketch styles, richer on Shuimo/Documentary) */}
      {vignetteOpacity > 0 ? (
        <AbsoluteFill
          style={{
            background: `radial-gradient(circle at center, transparent 52%, rgba(10, 9, 8, ${vignetteOpacity}) 100%)`,
            pointerEvents: "none",
          }}
        />
      ) : null}

      {/* Style-aware foreground particles (enabled for Shuimo & Anime-Metaphor) */}
      {enableInkParticles ? (
        <InkParticles seed={index + 1} accentHex={accentHex} count={16} />
      ) : null}

      {/* Word-by-word Kinetic Caption */}
      <KineticCaption
        text={shot.vo_text}
        durationInFrames={durationInFrames}
        styleMode={projectManifest.subtitle_style || "outline"}
        fontSize={projectManifest.subtitle_font_size || 52}
        marginV={projectManifest.subtitle_margin_v || 340}
        highlightColor={accentHex}
      />

      {/* Per-shot VO Audio */}
      {shot.audio_src ? <Audio src={staticFile(shot.audio_src)} /> : null}
    </AbsoluteFill>
  );
};

export const YaxStudioVideo: React.FC = () => {
  const frame = useCurrentFrame();
  const { durationInFrames, fps } = useVideoConfig();
  const titleFrames = Math.round((projectManifest.title_duration || 2.2) * fps);
  const overlapFrames = Math.round(0.6 * fps);

  let cursor = titleFrames - overlapFrames;

  return (
    <AbsoluteFill style={{ backgroundColor: "#080808" }}>
      <Sequence from={0} durationInFrames={titleFrames}>
        <TitleCard
          title={projectManifest.project_title}
          episode={projectManifest.episode_label}
          durationInFrames={titleFrames}
        />
      </Sequence>

      {projectManifest.shots.map((shot, idx) => {
        const durFrames = Math.round(shot.duration * fps);
        const startFrame = Math.max(0, cursor);
        cursor += durFrames - overlapFrames;
        return (
          <Sequence key={shot.id} from={startFrame} durationInFrames={durFrames}>
            <ShuimoShot shot={shot} index={idx} durationInFrames={durFrames} />
          </Sequence>
        );
      })}

      {/* Subtle Golden Progress Line (especially nice for Long-Form / Reels pacing) */}
      <div
        style={{
          position: "absolute",
          bottom: 0,
          left: 0,
          height: 5,
          width: `${(frame / Math.max(1, durationInFrames)) * 100}%`,
          background: "linear-gradient(90deg, #8B6933, #F6C96E)",
          opacity: 0.85,
        }}
      />

      {projectManifest.bgm_src ? <Audio src={staticFile(projectManifest.bgm_src)} volume={0.18} loop /> : null}
    </AbsoluteFill>
  );
};
