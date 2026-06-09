import { useState, useEffect, useCallback } from "react";
import MonitorTab from "./components/MonitorTab.jsx";
import TriageTab from "./components/TriageTab.jsx";
import SignalsTab from "./components/SignalsTab.jsx";
import InvestigateTab from "./components/InvestigateTab.jsx";
import TraceTab from "./components/TraceTab.jsx";

const TABS = [
  { id: "monitor",     label: "Monitor",     icon: "⚡" },
  { id: "triage",      label: "Triage",      icon: "📋" },
  { id: "signals",     label: "Signals",     icon: "📡" },
  { id: "investigate", label: "Investigate",  icon: "🔍" },
  { id: "trace",       label: "Trace",        icon: "🕸" },
];

function getHashTab() {
  const hash = window.location.hash.replace("#", "");
  return TABS.find((t) => t.id === hash)?.id ?? "monitor";
}

export default function App() {
  const [activeTab, setActiveTab] = useState(getHashTab);
  const [status, setStatus] = useState(null);
  // Shared state: pre-fill address in Investigate/Trace from other tabs
  const [prefilledAddress, setPrefilledAddress] = useState("");
  const [prefilledTab, setPrefilledTab] = useState(null);
  // Lifted job state — survives tab switches so components can reconnect on remount
  const [investigateJob, setInvestigateJob] = useState(null); // { jobId, address, chain }
  const [traceJob, setTraceJob] = useState(null);             // { jobId, address, chain, direction, depth, minEth }

  useEffect(() => {
    const onHash = () => setActiveTab(getHashTab());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    window.location.hash = activeTab;
  }, [activeTab]);

  useEffect(() => {
    const poll = () =>
      fetch("/api/status")
        .then((r) => r.json())
        .then(setStatus)
        .catch(() => {});
    poll();
    const id = setInterval(poll, 15000);
    return () => clearInterval(id);
  }, []);

  const navigateTo = useCallback((tab, address = "") => {
    setPrefilledAddress(address);
    setPrefilledTab(tab);
    setActiveTab(tab);
  }, []);

  // Clear prefill once consumed
  const consumePrefill = useCallback(() => {
    setPrefilledAddress("");
    setPrefilledTab(null);
  }, []);

  return (
    <div className="flex flex-col h-full min-h-screen bg-navy-900">
      {/* Header */}
      <header className="flex items-center justify-between px-6 py-3 bg-navy-800 border-b border-navy-600 shrink-0">
        <div className="flex items-center gap-3">
          <span className="text-xl">⛓</span>
          <div>
            <h1 className="text-sm font-bold text-slate-100 tracking-wider uppercase">
              Blockchain Intelligence Dashboard
            </h1>
            <p className="text-xs text-slate-500">On-chain forensics toolkit</p>
          </div>
        </div>
        <StatusBadge status={status} />
      </header>

      {/* Tab bar */}
      <nav className="flex gap-1 px-6 pt-3 bg-navy-900 border-b border-navy-600 shrink-0">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`
              px-5 py-2 text-sm font-mono rounded-t transition-colors
              ${activeTab === tab.id
                ? "bg-navy-800 text-slate-100 border border-b-0 border-navy-600"
                : "text-slate-500 hover:text-slate-300 hover:bg-navy-800/50"}
            `}
          >
            <span className="mr-2">{tab.icon}</span>
            {tab.label}
          </button>
        ))}
      </nav>

      {/* Tab content */}
      <main className="flex-1 overflow-hidden">
        {activeTab === "monitor" && (
          <MonitorTab onInvestigate={(addr) => navigateTo("investigate", addr)} />
        )}
        {activeTab === "triage" && (
          <TriageTab onInvestigate={(addr) => navigateTo("investigate", addr)} />
        )}
        {activeTab === "signals" && (
          <SignalsTab
            onInvestigate={(addr) => navigateTo("investigate", addr)}
          />
        )}
        {activeTab === "investigate" && (
          <InvestigateTab
            job={investigateJob}
            onJobStart={setInvestigateJob}
            prefillAddress={prefilledTab === "investigate" ? prefilledAddress : ""}
            onConsumed={consumePrefill}
            onTrace={(addr) => navigateTo("trace", addr)}
          />
        )}
        {activeTab === "trace" && (
          <TraceTab
            job={traceJob}
            onJobStart={setTraceJob}
            prefillAddress={prefilledTab === "trace" ? prefilledAddress : ""}
            onConsumed={consumePrefill}
            onInvestigate={(addr) => navigateTo("investigate", addr)}
          />
        )}
      </main>
    </div>
  );
}

function StatusBadge({ status }) {
  if (!status) return <div className="w-2 h-2 rounded-full bg-slate-600 animate-pulse" />;
  return (
    <div className="flex items-center gap-4 text-xs text-slate-400">
      <div className="flex items-center gap-1.5">
        <span
          className={`w-2 h-2 rounded-full ${status.monitor_running ? "bg-green-400 animate-pulse" : "bg-slate-600"}`}
        />
        <span>{status.monitor_running ? "Monitor active" : "Monitor offline"}</span>
      </div>
      {status.active_jobs > 0 && (
        <div className="flex items-center gap-1.5">
          <span className="w-2 h-2 rounded-full bg-yellow-400 animate-pulse" />
          <span>{status.active_jobs} job{status.active_jobs !== 1 ? "s" : ""} running</span>
        </div>
      )}
    </div>
  );
}
