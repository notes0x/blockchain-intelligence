import { WatchButton } from "blockchain-intelligence-dashboard";

const ADDR = "0x28C6c06298d514Db089934071355E5743bf21d60";

// WatchButton calls fetch('/api/watchlist/check/:addr') on mount. There's no
// backend in the preview sandbox, so stub fetch to return the resting state
// (not-watched) — otherwise the button renders its red error state.
if (typeof window !== "undefined") {
  (window as any).fetch = (url: any) =>
    Promise.resolve({
      ok: true,
      json: () =>
        Promise.resolve(String(url).includes("/check/") ? { watched: false } : {}),
    });
}

const Frame = ({ children }: { children: any }) => (
  <div style={{ background: "var(--bg-page)", padding: 28, fontFamily: "var(--font-ui)" }}>
    {children}
  </div>
);

export const Default = () => (
  <Frame>
    <WatchButton address={ADDR} label="Binance 14" />
  </Frame>
);

export const Sizes = () => (
  <Frame>
    <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
      <WatchButton address={ADDR} size="sm" />
      <WatchButton address={ADDR} size="md" />
    </div>
  </Frame>
);
