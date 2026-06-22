import { ScoreCard } from "blockchain-intelligence-dashboard";

const Frame = ({ children }: { children: any }) => (
  <div style={{ background: "var(--bg-page)", padding: 24, fontFamily: "var(--font-ui)", width: 720 }}>
    {children}
  </div>
);

const ELEVATED = [
  "Target : 0x28C6c06298d514Db089934071355E5743bf21d60",
  "Chain : ethereum",
  "Generated : 2026-06-22 07:00 UTC",
  "IDENTITY",
  "Address Type : EOA",
  "Label : Binance 14",
  "ACTIVITY WINDOW",
  "First Tx : 2021-08-04",
  "Last Tx : 2026-06-21",
  "Active Days : 1783",
  "VOLUME",
  "Total In : 482.19 ETH",
  "Total Out : 478.66 ETH",
  "Tx Count : 12044",
  "BALANCE SHEET",
  "Current Balance : 3.53 ETH",
  "Net Flow : +3.53 ETH",
  "COUNTERPARTIES",
  "Top 5 Funders",
  "0x1f9090aaE28b8a3dCeaDf281B0F12828e676c326    120.50 ETH (44 txs)",
  "Kraken Hot Wallet                              88.20 ETH (31 txs)",
  "Top 5 Recipients",
  "0xA9D1e08C7793af67e9d92fe308d5697Fb81d3E43     97.10 ETH (52 txs)",
  "RISK FLAGS",
  "🔴 [HIGH    ] MIXER_INTERACTION",
  "  3 transfers to Tornado Cash router within 48h",
  "🟡 [MEDIUM  ] HIGH_VELOCITY",
  "  18 inbound transactions in a 30-minute window",
  "SANCTIONS SCREENING",
  "No OFAC SDN hits",
];

const SANCTIONED = [
  "Target : 0x8589427373D6D84E98730D7795D8f6f8731FDA16",
  "Chain : ethereum",
  "Generated : 2026-06-22 07:00 UTC",
  "IDENTITY",
  "Address Type : EOA",
  "Label : Tornado.Cash Donation",
  "VOLUME",
  "Total In : 9120.40 ETH",
  "Total Out : 9120.40 ETH",
  "Tx Count : 488",
  "BALANCE SHEET",
  "Current Balance : 0.00 ETH",
  "RISK FLAGS",
  "🚨 [CRITICAL ] SANCTIONS_HIT",
  "  Address present on the OFAC SDN list (added 2022-08-08)",
  "🔴 [HIGH    ] MIXER_INTERACTION",
  "  Direct deposits to Tornado Cash pools",
  "SANCTIONS SCREENING",
  "OFAC SDN match detected",
];

export const ElevatedRisk = () => (
  <Frame>
    <ScoreCard lines={ELEVATED} />
  </Frame>
);

export const Sanctioned = () => (
  <Frame>
    <ScoreCard lines={SANCTIONED} />
  </Frame>
);
