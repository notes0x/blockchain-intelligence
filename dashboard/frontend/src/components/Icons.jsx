/**
 * Professional SVG icons for blockchain intelligence dashboard.
 * Replaces emoji with consistent, scalable vector icons.
 * All icons sized 12×12 by default, customizable via size prop.
 */

export function MonitorIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <rect x="1" y="2" width="10" height="7" rx="0.5" />
      <path d="M3 9h6M4.5 9v1.5M7.5 9v1.5" strokeLinecap="round" />
    </svg>
  );
}

export function ChecklistIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <path d="M2.5 3h7M2.5 6h7M2.5 9h4M10.5 7l1 1 1.5-1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function SearchIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <circle cx="5" cy="5" r="3.5" />
      <path d="M7.5 7.5l3 3" strokeLinecap="round" />
    </svg>
  );
}

export function NetworkIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <circle cx="6" cy="6" r="1.5" />
      <circle cx="2" cy="2" r="1" />
      <circle cx="10" cy="2" r="1" />
      <circle cx="2" cy="10" r="1" />
      <circle cx="10" cy="10" r="1" />
      <line x1="3" y1="2.7" x2="5.2" y2="5.3" />
      <line x1="9" y1="2.7" x2="6.8" y2="5.3" />
      <line x1="3" y1="9.3" x2="5.2" y2="6.7" />
      <line x1="9" y1="9.3" x2="6.8" y2="6.7" />
    </svg>
  );
}

export function AlertIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <path d="M6 1l5 9H1l5-9z" strokeLinejoin="round" />
      <path d="M6 5v2M6 9.5h0.01" strokeLinecap="round" />
    </svg>
  );
}

export function ShieldIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <path d="M6 1l4 2v3.5c0 2-4 4-4 4s-4-2-4-4V3l4-2z" strokeLinejoin="round" />
    </svg>
  );
}

export function ShieldCheckIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <path d="M6 1l4 2v3.5c0 2-4 4-4 4s-4-2-4-4V3l4-2z" strokeLinejoin="round" />
      <path d="M4.5 6L5.5 7 7.5 5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function ShieldSlashIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <path d="M6 1l4 2v3.5c0 2-4 4-4 4s-4-2-4-4V3l4-2z" strokeLinejoin="round" />
      <line x1="1" y1="10" x2="11" y2="2" strokeLinecap="round" />
    </svg>
  );
}

export function InfoIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <circle cx="6" cy="6" r="5" />
      <path d="M6 4v0.01M6 6v2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function ClipboardIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <path d="M3.5 2.5H3c-.5 0-1 .5-1 1v7c0 .5.5 1 1 1h6c.5 0 1-.5 1-1v-7c0-.5-.5-1-1-1H8.5" />
      <rect x="4" y="1" width="4" height="1.5" rx="0.25" />
    </svg>
  );
}

export function PauseIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <rect x="1.5" y="2" width="2" height="8" rx="0.25" />
      <rect x="8.5" y="2" width="2" height="8" rx="0.25" />
    </svg>
  );
}

export function PlayIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <path d="M2 1v10l8-5-8-5z" strokeLinejoin="round" />
    </svg>
  );
}

export function CopyIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.5">
      <rect x="4" y="1" width="7" height="9" rx="1" />
      <path d="M2 3.5V10a1 1 0 001 1h5" />
    </svg>
  );
}

export function ChevronDownIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.5">
      <polyline points="2 4 6 8 10 4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function ChevronUpIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.5">
      <polyline points="10 8 6 4 2 8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function LinkIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <path d="M5 1.5H3.5c-1.1 0-2 .9-2 2v5c0 1.1.9 2 2 2h5c1.1 0 2-.9 2-2V7" strokeLinecap="round" />
      <path d="M7 1v4h4" strokeLinecap="round" strokeLinejoin="round" />
      <line x1="4" y1="8" x2="8" y2="4" strokeLinecap="round" />
    </svg>
  );
}

export function CriticalIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="currentColor" stroke="none">
      <circle cx="6" cy="6" r="5" />
      <path d="M6 3v3M6 8.5h0.01" fill="white" stroke="none" />
    </svg>
  );
}

export function WarningIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="currentColor" stroke="none">
      <path d="M6 1l5 9H1l5-9z" />
      <path d="M6 5v2M6 9.5h0.01" fill="white" />
    </svg>
  );
}

export function SuccessIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="currentColor" stroke="none">
      <circle cx="6" cy="6" r="5" />
      <path d="M4.5 6.5L5.5 7.5 8 5" stroke="white" strokeWidth="1" fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function InfoCircleIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="currentColor" stroke="none">
      <circle cx="6" cy="6" r="5" />
      <path d="M6 4v0.01M6 6v2" stroke="white" strokeWidth="1" fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function XIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.5">
      <line x1="2" y1="2" x2="10" y2="10" strokeLinecap="round" />
      <line x1="10" y1="2" x2="2" y2="10" strokeLinecap="round" />
    </svg>
  );
}

export function EditIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <path d="M7.5 2l2.5 2.5-5.5 5.5H2v-2.5L7.5 2z" strokeLinejoin="round" />
      <line x1="6" y1="3.5" x2="8.5" y2="6" strokeLinecap="round" />
    </svg>
  );
}

export function RefreshIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <path d="M10 6A4 4 0 116 2" strokeLinecap="round" />
      <polyline points="8.5 1.5 10.5 2.5 9.5 4.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function PowerIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <path d="M6 1v4" strokeLinecap="round" />
      <path d="M3.2 3.2a4 4 0 105.6 0" strokeLinecap="round" />
    </svg>
  );
}

export function StopIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <rect x="2.5" y="2.5" width="7" height="7" rx="0.5" />
    </svg>
  );
}

export function TerminalIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <rect x="1" y="1.5" width="10" height="9" rx="0.5" />
      <path d="M3 4.5l2 1.5-2 1.5M6.5 8h2.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function SignalIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <path d="M1 9.5c1.3-1.3 3-2 5-2s3.7.7 5 2" strokeLinecap="round" />
      <path d="M3 7.5C3.8 6.7 4.9 6.2 6 6.2s2.2.5 3 1.3" strokeLinecap="round" />
      <path d="M5 5.5c.3-.2.6-.3 1-.3s.7.1 1 .3" strokeLinecap="round" />
      <circle cx="6" cy="10" r="0.6" fill="currentColor" />
    </svg>
  );
}

export function FolderIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.5">
      <path d="M1 10V4L2 3h3l1.5 1.5H11V10H1z" strokeLinejoin="round" />
    </svg>
  );
}

// NEW: WalletCompare — two side-by-side panels with a divider, reads as "compare".
export function CompareIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <rect x="0.75" y="1.5" width="4.5" height="9" rx="0.5" />
      <rect x="6.75" y="1.5" width="4.5" height="9" rx="0.5" />
      <path d="M6 1.5v9" strokeDasharray="1 1" />
    </svg>
  );
}

// NEW: HomeDispatcher — simple house glyph for the Home landing tab.
export function HomeIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.2">
      <path d="M1.5 6L6 1.5 10.5 6" strokeLinejoin="round" />
      <path d="M2.75 5.5V10.5h6.5V5.5" strokeLinejoin="round" />
      <path d="M4.75 10.5V7.5h2.5v3" strokeLinejoin="round" />
    </svg>
  );
}
