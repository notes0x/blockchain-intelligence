import { LabelModal } from "blockchain-intelligence-dashboard";

// LabelModal renders a full-viewport overlay (position: fixed; inset: 0).
// A fixed element is out of document flow, so a screenshot can't size to it.
// Wrapping in a `transform`ed box makes that box the containing block for the
// fixed overlay AND gives it real layout height — the dialog renders centered
// on its dimmed scrim, fully captured.
export const Dialog = () => (
  <div
    style={{
      position: "relative",
      width: 560,
      height: 760,
      transform: "translateZ(0)",
      background: "var(--bg-page)",
    }}
  >
    <LabelModal
      address="0x28C6c06298d514Db089934071355E5743bf21d60"
      onSave={() => {}}
      onClose={() => {}}
    />
  </div>
);
