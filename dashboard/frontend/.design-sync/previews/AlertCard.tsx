import { AlertCard } from "blockchain-intelligence-dashboard";

const Frame = ({ children }: { children: any }) => (
  <div style={{ background: "var(--bg-page)", padding: 24, fontFamily: "var(--font-ui)", width: 560 }}>
    {children}
  </div>
);

const noop = () => {};

export const KnownAddress = () => (
  <Frame>
    <AlertCard
      onInvestigate={noop}
      onLabelAddress={noop}
      alert={{
        alert_type: "KNOWN_ADDRESS_TRANSACTION",
        alert_id: "AL-10293",
        timestamp_utc: "2026-06-22 06:51 UTC",
        matched_address: "0x28C6c06298d514Db089934071355E5743bf21d60",
        address_label: "Binance 14",
        counterparty_address: "0x8589427373D6D84E98730D7795D8f6f8731FDA16",
        counterparty_label: "Tornado.Cash",
        value_eth: "12.4",
        direction: "OUT",
        token_symbol: "ETH",
        block_number: 20451233,
        explorer_url: "https://etherscan.io/tx/0xabc",
      }}
    />
  </Frame>
);

export const FanIn = () => (
  <Frame>
    <AlertCard
      onInvestigate={noop}
      onLabelAddress={noop}
      alert={{
        alert_type: "FAN_IN_DETECTED",
        alert_id: "AL-10318",
        timestamp_utc: "2026-06-22 06:58 UTC",
        matched_address: "0xA9D1e08C7793af67e9d92fe308d5697Fb81d3E43",
        unique_sender_count: 14,
        total_eth_received: "58.2041",
        window_minutes: 30,
        senders: "0x1f90…c326, 0x8589…DA16, 0x2faf…91ab, 0x6b17…1d0F, 0xdac1…ec7d",
        block_number: 20451301,
        explorer_url: "https://etherscan.io/address/0xA9D1e08C7793af67e9d92fe308d5697Fb81d3E43",
      }}
    />
  </Frame>
);

export const Velocity = () => (
  <Frame>
    <AlertCard
      onInvestigate={noop}
      onLabelAddress={noop}
      alert={{
        alert_type: "VELOCITY_ALERT",
        alert_id: "AL-10324",
        timestamp_utc: "2026-06-22 07:01 UTC",
        matched_address: "0x6B175474E89094C44Da98b954EedeAC495271d0F",
        eth_received_window: "33.1",
        tx_count_in_window: 21,
        velocity_window_minutes: 15,
        velocity_signals: "burst inbound, repeated counterparties",
        block_number: 20451355,
        explorer_url: "https://etherscan.io/address/0x6B175474E89094C44Da98b954EedeAC495271d0F",
      }}
    />
  </Frame>
);

export const SpoofToken = () => (
  <Frame>
    <AlertCard
      onInvestigate={noop}
      onLabelAddress={noop}
      alert={{
        alert_type: "SPOOF_TOKEN_SENDER",
        alert_id: "AL-10330",
        timestamp_utc: "2026-06-22 07:04 UTC",
        matched_address: "0xdAC17F958D2ee523a2206206994597C13D831ec7",
        token_symbol: "USDC",
        spoof_reason: "Lookalike contract impersonating a stablecoin",
        resembles: "USD Coin (USDC)",
        token_creator: "0x000000000000000000000000000000000000dead",
        block_number: 20451390,
        explorer_url: "https://etherscan.io/address/0xdAC17F958D2ee523a2206206994597C13D831ec7",
      }}
    />
  </Frame>
);
