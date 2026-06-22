import { ScoreBadge } from "blockchain-intelligence-dashboard";

const Frame = ({ children }: { children: any }) => (
  <div style={{ background: "var(--bg-page)", padding: 28, fontFamily: "var(--font-ui)" }}>
    {children}
  </div>
);

export const Critical = () => (
  <Frame>
    <ScoreBadge score={95} size="lg" />
  </Frame>
);

export const High = () => (
  <Frame>
    <ScoreBadge score={72} size="md" />
  </Frame>
);

export const Medium = () => (
  <Frame>
    <ScoreBadge score={48} size="md" />
  </Frame>
);

export const Low = () => (
  <Frame>
    <ScoreBadge score={18} size="md" />
  </Frame>
);

export const Sizes = () => (
  <Frame>
    <div style={{ display: "flex", gap: 28, alignItems: "flex-end" }}>
      <ScoreBadge score={88} size="sm" />
      <ScoreBadge score={88} size="md" />
      <ScoreBadge score={88} size="lg" />
    </div>
  </Frame>
);
