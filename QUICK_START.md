# Blockchain Intelligence Toolkit — Quick Start Guide
**v5.0 Simplified Command Reference**

---

## 🚀 STARTUP — Layer 1 (Real-Time Monitoring)

### Start Fresh Monitor Session
```bash
cd /home/digitalhub/work/notebooks/py_analysis

# Create new tmux session and start chain monitoring
tmux new-session -s monitor -d
tmux send-keys -t monitor "python chain_monitor.py --catchup-blocks 600 --auto-triage" Enter

# Or with larger catchup (after reboot)
tmux send-keys -t monitor "python chain_monitor.py --catchup-blocks 1000 --auto-triage" Enter
```

### Reattach to Existing Session
```bash
tmux attach -t monitor
# Detach WITHOUT stopping: press Ctrl+B then D
```

### Check Session Status
```bash
tmux ls                    # List all sessions
tmux capture-pane -t monitor:0 -p | head -50  # View last 50 lines
```

---

## 🚀 STARTUP — Layer 2 (Dashboard)

### Start Dashboard Backend + Frontend
```bash
cd /home/digitalhub/work/notebooks/py_analysis/dashboard
./start.sh
# Opens at http://localhost:5000
```

Or manually:
```bash
cd dashboard/frontend && npm run build && cd ..
python app.py  # Flask backend on port 5000
```

---

## 📊 LAYER 1 — Five Core Scripts

### 1. Chain Monitor (Auto-Running in tmux)
```bash
python chain_monitor.py --catchup-blocks 600 --auto-triage
```
- Scans all blocks in real-time
- Fires 5-step detection pipeline
- Auto-triages high-confidence alerts
- **Run continuously in tmux**

### 2. Auto-Triage Workers (Spawned by chain_monitor)
```bash
# Never run manually — spawned automatically by Step 5
python auto_triage_worker.py <ADDRESS> <ALERT_ID> <ALERT_TYPE> <ALERTS_DIR> <CHAIN>
```

### 3. Batch Triage (End-of-Day Review)
```bash
# Triage all alerts since last run
python triage_alerts.py --skip-known --min-eth 1.0

# High-value alerts only
python triage_alerts.py --min-eth 5.0

# Specific alerts
python triage_alerts.py --alert-ids ALERT-000182 ALERT-000183

# Re-run from scratch
python triage_alerts.py --ignore-state
```

### 4. Wallet Investigation (Manual, HIGH/CRITICAL only)
```bash
# Ethereum (default)
python wallet_investigator.py 0xADDRESS

# Other chains (free tier: arbitrum, polygon)
python wallet_investigator.py 0xADDRESS arbitrum
python wallet_investigator.py 0xADDRESS polygon

# Paid tier: base, optimism, bsc, avalanche
python wallet_investigator.py 0xADDRESS base
```

### 5. Multi-Hop Tracer (Fund Flow Following)
```bash
# Forward trace: where did the money go?
python multi_hop_tracer.py 0xADDRESS forward 2 0.1 ethereum

# Backward trace: where did the money come from?
python multi_hop_tracer.py 0xADDRESS backward 2 0.1 ethereum

# Deeper investigation (high-value cases)
python multi_hop_tracer.py 0xADDRESS backward 3 1.0 ethereum
python multi_hop_tracer.py 0xADDRESS forward 3 1.0 ethereum
```

---

## 📋 Daily Operations Checklist

### Morning (5 min)
```bash
# 1. Check for any RED auto-triage hits overnight
tmux attach -t monitor
# Review terminal for CRITICAL alerts

# 2. View auto-triage results
cat triage/auto_triage_results.csv | tail -20

# 3. Detach (don't stop)
# Press Ctrl+B then D
```

### Midday (15 min)
```bash
# Manual triage of high-value alerts
python triage_alerts.py --skip-known --min-eth 1.0

# If PASSTHROUGH_PATTERN flag found
python multi_hop_tracer.py 0xADDRESS forward 2 0.1 ethereum

# If SUSPICIOUS_PROXIMITY found
python multi_hop_tracer.py 0xADDRESS backward 2 0.1 ethereum
```

### Evening (5 min)
```bash
# Review all activity for the day
python triage_alerts.py --show-log

# Check what infrastructure was auto-excluded
cat alerts/fan_in_excludes.json

# Archive CSV if it's very large (>50MB)
mv alerts/chain_monitor_alerts.csv alerts/alerts_$(date +%Y%m%d).csv
```

---

## 🔴 Alert Type Reference

| Alert Type | Auto-Triage? | Action |
|-----------|------|--------|
| **KNOWN_ADDRESS_TRANSACTION** | ✅ Always | Watchlist hit — immediate escalation |
| **FAN_IN_DETECTED** | ✅ If 8+ senders + 1 ETH | Multiple wallets → one recipient (suspicious aggregation) |
| **VELOCITY_ALERT** | ✅ If <50 txs + 5+ ETH in 30min | New/fresh wallet moving fast (drain script?) |
| **SPOOF_TOKEN_SENDER** | ✅ If 5+ recipients in 30min | Homoglyph token distribution (phishing campaign) |
| **SPOOF_CONTRACT_DEPLOYED** | ✅ Always | Fake ERC-20 deployed (airdrop scam) |

---

## 🎯 Investigation Workflow (Complete)

```bash
# Step 1: Profile the address (ALWAYS FIRST)
python wallet_investigator.py 0xTARGET ethereum

# Step 2: If PASSTHROUGH_PATTERN flag detected
python multi_hop_tracer.py 0xTARGET forward 2 0.1 ethereum

# Step 3: If unknown funding source
python multi_hop_tracer.py 0xTARGET backward 2 0.1 ethereum

# Step 4: If bridge detected, continue on that chain
python multi_hop_tracer.py 0xTARGET forward 2 0.1 arbitrum

# Step 5: Profile any high-retention wallets found
python wallet_investigator.py 0xOTHER_ADDR ethereum
```

---

## 🛑 Stopping & Restarting

### Stop Monitor (Graceful)
```bash
tmux attach -t monitor
# Press Ctrl+C to stop chain_monitor.py
# Session stays in tmux, detach with Ctrl+B then D
```

### Kill Session Completely
```bash
tmux kill-session -t monitor
```

### Restart After Reboot
```bash
cd /home/digitalhub/work/notebooks/py_analysis
tmux new-session -s monitor -d
tmux send-keys -t monitor "python chain_monitor.py --catchup-blocks 1000 --auto-triage" Enter
```

---

## 📂 Output Locations

```
alerts/
  ├── chain_monitor_alerts.csv       # All detected alerts
  ├── fan_in_excludes.json           # Infrastructure auto-excluded
  └── triage/
      ├── triage_log.csv             # Manual triage decisions
      └── auto_triage_results.csv    # Auto-triage findings

0xADDRESS.../                        # Investigation outputs per address
  ├── output_...normal.csv           # Normal transactions
  ├── output_...internal.csv         # Internal transactions
  ├── output_...erc20.csv            # ERC-20 transfers
  ├── bridge_events_....csv          # Cross-chain bridges
  ├── trace_....forward.csv          # Forward trace graph
  ├── trace_....backward.csv         # Backward trace graph
  └── graph_export.gexf/graphml      # Graph for Gephi/NetworkX
```

---

## 🔗 Supported Chains

| Chain | Status | Key |
|-------|--------|-----|
| Ethereum | ✅ Free | `ethereum` |
| Arbitrum | ✅ Free | `arbitrum` |
| Polygon | ✅ Free | `polygon` |
| Base | 🔒 Paid | `base` |
| Optimism | 🔒 Paid | `optimism` |
| BSC | 🔒 Paid | `bsc` |
| Avalanche | 🔒 Paid | `avalanche` |

---

## ⚠️ Important Notes

1. **Always run `wallet_investigator.py` BEFORE `multi_hop_tracer.py`** — investigation gives you the full picture first
2. **Never increase `depth` beyond 3** — depth=3 with min_eth=0.01 can run for hours
3. **For fresh wallets**, use `min_eth=0.1` to reduce noise
4. **For high-value cases**, use `min_eth=1.0` to focus on material flows
5. **Archive old alert CSVs** — `chain_monitor_alerts.csv` grows ~50MB per week
6. **Check `fan_in_excludes.json`** — infrastructure filters prevent false positives

---

## 🚨 Emergency Commands

```bash
# View monitor in real-time
tmux attach -t monitor

# See last 100 lines of alerts
tmux capture-pane -t monitor:0 -p | tail -100

# Check if auto-triage is running
ps aux | grep auto_triage

# Kill stuck auto-triage worker
pkill -f auto_triage_worker.py

# Clear alert cache and restart
rm alerts/chain_monitor_alerts.csv
tmux send-keys -t monitor C-c
tmux send-keys -t monitor "python chain_monitor.py --catchup-blocks 1000 --auto-triage" Enter
```

---

**Last Updated:** 2026-06-08  
**System Version:** v5.0 (Production Release)  
**Created By:** Claude Code + v5.0 Reference Manual
