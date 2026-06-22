import { CopyAddress } from "blockchain-intelligence-dashboard";

const ADDR = "0x28C6c06298d514Db089934071355E5743bf21d60";

const Frame = ({ children }: { children: any }) => (
  <div style={{ background: "var(--bg-page)", padding: 28, fontFamily: "var(--font-ui)" }}>
    {children}
  </div>
);

export const Truncated = () => (
  <Frame>
    <CopyAddress address={ADDR} />
  </Frame>
);

export const WithLabel = () => (
  <Frame>
    <CopyAddress address={ADDR}>
      <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.8rem", color: "var(--text-primary)" }}>
        Binance 14
      </span>
    </CopyAddress>
  </Frame>
);

export const FullAddress = () => (
  <Frame>
    <CopyAddress address={ADDR} showFull />
  </Frame>
);
