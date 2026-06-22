import { TokenBadge } from "blockchain-intelligence-dashboard";

const Frame = ({ children }: { children: any }) => (
  <div style={{ background: "var(--bg-page)", padding: 28, fontFamily: "var(--font-ui)" }}>
    <div style={{ display: "flex", gap: 8, alignItems: "center" }}>{children}</div>
  </div>
);

export const Stablecoins = () => (
  <Frame>
    <TokenBadge symbol="USDC" />
    <TokenBadge symbol="USDT" />
  </Frame>
);

export const Native = () => (
  <Frame>
    <TokenBadge symbol="ETH" />
    <TokenBadge symbol="WETH" />
  </Frame>
);

export const Other = () => (
  <Frame>
    <TokenBadge symbol="DAI" />
    <TokenBadge symbol="LINK" />
  </Frame>
);
