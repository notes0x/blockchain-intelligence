import { LabelButton } from "blockchain-intelligence-dashboard";

const Frame = ({ children }: { children: any }) => (
  <div style={{ background: "var(--bg-page)", padding: 28, fontFamily: "var(--font-ui)" }}>
    {children}
  </div>
);

export const Default = () => (
  <Frame>
    <LabelButton address="0x28C6c06298d514Db089934071355E5743bf21d60" onLabelAddress={() => {}} />
  </Frame>
);

export const InRow = () => (
  <Frame>
    <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
      <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.8rem", color: "var(--accent-cyan)" }}>
        0x28C6·····3bf21d60
      </span>
      <LabelButton address="0x28C6c06298d514Db089934071355E5743bf21d60" onLabelAddress={() => {}} />
    </div>
  </Frame>
);
