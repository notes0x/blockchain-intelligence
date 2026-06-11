import { useEffect, useRef, useState } from "react";
import AnsiToHtml from "ansi-to-html";

function escapeHtml(text) {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

/**
 * LiveStream — renders an SSE endpoint as a scrolling terminal.
 * ANSI escape codes in incoming lines are converted to colored HTML
 * spans (ansi-to-html), so chain_monitor output renders like a real
 * terminal. Lines are stored as {raw, html}: raw drives the keyword
 * color heuristic, html is what gets rendered.
 * Props:
 *   url        — SSE endpoint URL
 *   active     — start streaming when true
 *   onDone     — called with {status} when the stream ends
 *   maxLines   — cap terminal history (default 2000)
 */
export default function LiveStream({ url, active, onDone, maxLines = 2000 }) {
  const [lines, setLines] = useState([]);
  const [done, setDone] = useState(false);
  const [status, setStatus] = useState(null);
  const bottomRef = useRef(null);
  const esRef = useRef(null);
  const convRef = useRef(null);

  useEffect(() => {
    if (!active || !url) return;
    setLines([]);
    setDone(false);
    setStatus(null);

    // Fresh converter per stream: stream:true carries color state across
    // lines, so conversion happens once at arrival (never on re-render)
    // and never shares state with another stream.
    convRef.current = new AnsiToHtml({
      fg: "#E2E8F0",        // default foreground (matches --text-primary)
      bg: "#0D0F17",        // default background (matches --bg-page)
      newline: false,
      escapeXML: true,
      stream: true,
    });

    const es = new EventSource(url);
    esRef.current = es;

    es.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (msg.line !== undefined) {
          let html;
          try {
            html = convRef.current.toHtml(msg.line);
          } catch {
            html = escapeHtml(msg.line);
          }
          setLines((prev) => {
            const next = [...prev, { raw: msg.line, html }];
            return next.length > maxLines ? next.slice(-maxLines) : next;
          });
        }
        if (msg.done) {
          setDone(true);
          setStatus(msg.status);
          onDone?.({ status: msg.status });
          es.close();
        }
      } catch {}
    };

    es.onerror = () => {
      setDone(true);
      setStatus("error");
      onDone?.({ status: "error" });
      es.close();
    };

    return () => es.close();
  }, [url, active]);

  // Auto-scroll to bottom
  useEffect(() => {
    if (bottomRef.current) {
      bottomRef.current.scrollIntoView({ behavior: "smooth" });
    }
  }, [lines]);

  const colorLine = (line) => {
    if (/error|exception|traceback|fail/i.test(line)) return "text-red-400";
    if (/warning|warn/i.test(line)) return "text-yellow-400";
    if (/✅|success|complete|done/i.test(line)) return "text-green-400";
    if (/🚨|critical|high.severity/i.test(line)) return "text-red-500";
    if (/🔴|high/i.test(line)) return "text-orange-400";
    if (/🟡|medium/i.test(line)) return "text-yellow-400";
    if (/═{3,}|─{3,}/.test(line)) return "text-slate-500";
    if (/INTELLIGENCE REPORT|BALANCE SHEET|RISK FLAGS|IDENTITY|COUNTERPARTIES/i.test(line))
      return "text-cyan-400 font-bold";
    return "text-slate-300";
  };

  if (!active) return null;

  return (
    <div className="bg-navy-950 border border-navy-600 rounded-lg overflow-hidden">
      {/* Terminal header */}
      <div className="flex items-center justify-between px-4 py-2 bg-navy-800 border-b border-navy-600">
        <div className="flex gap-1.5">
          <span className="w-3 h-3 rounded-full bg-red-500/60" />
          <span className="w-3 h-3 rounded-full bg-yellow-500/60" />
          <span className="w-3 h-3 rounded-full bg-green-500/60" />
        </div>
        <div className="flex items-center gap-2 text-xs text-slate-500">
          {!done && <span className="w-2 h-2 rounded-full bg-green-400 animate-pulse" />}
          {!done ? "Running…" : (
            <span className={status === "done" ? "text-green-400" : "text-red-400"}>
              {status === "done" ? "Completed" : "Error"}
            </span>
          )}
        </div>
      </div>

      {/* Terminal body */}
      <div
        className="overflow-y-auto space-y-0.5"
        style={{
          height:      "420px",
          background:  "#0D0F17",
          fontFamily:  "var(--font-mono)",
          fontSize:    "0.75rem",
          lineHeight:  1.6,
          padding:     "12px 16px",
          whiteSpace:  "pre-wrap",   // preserve chain_monitor's indentation
          wordBreak:   "break-all",
        }}
      >
        {lines.length === 0 && !done && (
          <div className="text-slate-600 animate-pulse">Waiting for output…</div>
        )}
        {lines.map((line, i) => (
          <div
            key={i}
            className={`terminal-line ${colorLine(line.raw)}`}
            dangerouslySetInnerHTML={{ __html: line.html || " " }}
          />
        ))}
        <div ref={bottomRef} />
      </div>

      {/* Line count */}
      <div className="px-4 py-1.5 bg-navy-800 border-t border-navy-600 text-xs text-slate-600 flex justify-between">
        <span>{lines.length} lines</span>
        {done && <span className={status === "done" ? "text-green-500" : "text-red-500"}>
          {status === "done" ? "Exit 0" : "Non-zero exit"}
        </span>}
      </div>
    </div>
  );
}
