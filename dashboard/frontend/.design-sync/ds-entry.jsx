// Design-system entry for /design-sync. Re-exports the scoped reusable
// components as NAMED exports (the source files use default exports, which a
// synth `export *` entry would drop). Not imported by the app — sync input only.
export { default as TokenBadge } from "../src/components/TokenBadge.jsx";
export { default as ScoreBadge } from "../src/components/ScoreBadge.jsx";
export { default as ScoreCard } from "../src/components/ScoreCard.jsx";
export { default as CopyAddress } from "../src/components/CopyAddress.jsx";
export { default as AlertCard } from "../src/components/AlertCard.jsx";
export { default as LabelButton } from "../src/components/LabelButton.jsx";
export { default as LabelModal } from "../src/components/LabelModal.jsx";
export { WatchButton } from "../src/components/WatchButton.jsx";
