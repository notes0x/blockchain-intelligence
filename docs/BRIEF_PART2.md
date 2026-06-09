# Onchain Intelligence Platform — Agent Build Brief (Part 2)

This document is the direct continuation of Part 1. Read Part 1 first.
Both documents together form the complete specification.

---

## Complete Prompt Templates

These are the actual content of the 7 files in `prompts/`. Every variable in
curly braces maps exactly to a key in the `context_json` object assembled by
`signal_engine.py`. No variable should ever be missing — handle None values in
context assembly before the template is rendered, not inside the template.

---

### `prompts/pattern_a_cex_withdrawal_hold.txt`

```
A whale or institution just withdrew a significant amount from a centralized exchange 
and is holding it in a self-custody wallet.

Transaction data:
- Sender (exchange): {exchange_name}
- Receiver: {to_entity_name}
- Token: {token_symbol}
- Amount: {formatted_amount}
- USD Value: {formatted_usd}
- Time: {block_time_human}
- TX: {etherscan_tx_url}

Entity context (include if available):
- Position: {position_context}
- Historical activity: {history_summary}
- Last active: {last_active_human}

Write a concise tweet reporting this withdrawal.
Rules:
- If receiver is a named entity, use their name. If unknown, use short address.
- If position data shows unrealized P&L, include it (e.g. "sitting on a $4.2M gain").
- If this is a continuation of an accumulation series, mention cumulative totals.
- If the wallet was dormant, note the inactivity period.
- End with the Etherscan TX link.
- Neutral tone. No emojis. No exclamation marks.
```

---

### `prompts/pattern_b_cex_to_cex.txt`

```
Funds moved from one centralized exchange to another. This can signal:
an exchange migration, arbitrage setup, OTC flow, or operational transfer.

Transaction data:
- From exchange: {exchange_name}
- Intermediate address: {from_address_short}
- To exchange: {to_entity_name}
- Token: {token_symbol}
- Amount: {formatted_amount}
- USD Value: {formatted_usd}
- Time: {block_time_human}
- TX: {etherscan_tx_url}

Entity context (include if available):
- Intermediate wallet known as: {from_entity_name}
- Previous patterns: {history_summary}

Write a tweet reporting this cross-exchange transfer.
Rules:
- Name both exchanges explicitly (e.g. "from #Binance to #Coinbase").
- If the intermediate wallet belongs to a known entity, name them.
- Avoid speculating on reason unless behavioral context strongly supports it.
- If this entity has done this route before, note the pattern.
- End with Etherscan link.
- Neutral tone. No emojis.
```

---

### `prompts/pattern_c_cex_dex_hold.txt`

```
A wallet withdrew from a centralized exchange, immediately swapped tokens 
on a DEX, and is now holding the swapped tokens.

Transaction sequence:
1. Withdrew {formatted_amount} {token_symbol} ({formatted_usd}) from {exchange_name}
2. Swapped on {dex_name}: {swap_in_amount} {swap_in_token} → {swap_out_amount} {swap_out_token}
3. Currently holding in wallet: {to_entity_name}

Time: {block_time_human}
TX: {etherscan_tx_url}

Entity context (include if available):
- Wallet identity: {from_entity_name}
- Position in {swap_out_token}: {position_context}
- Historical swaps: {history_summary}

Write a tweet reporting this withdrawal + swap sequence.
Rules:
- Report both the withdrawal and the swap as a connected action.
- Use → to show the swap direction: "swapped 5,000 $USDC → 2.8 $ETH"
- If entity is known, name them. If wallet is new/unknown, note it.
- If the entity is building a position in the received token, frame it as accumulation.
- End with Etherscan or Arkham link.
```

---

### `prompts/pattern_d_cex_dex_cex.txt`

```
A wallet withdrew from one exchange, traded on a DEX, then deposited 
to an exchange. This is a significant pattern — possible arbitrage, 
token exit, or wash routing.

Transaction sequence:
1. Withdrew from {exchange_name}: {formatted_amount} {token_symbol}
2. Swapped on {dex_name}: {swap_in_amount} {swap_in_token} → {swap_out_amount} {swap_out_token}
3. Deposited to {to_entity_name}: {deposit_amount} {deposit_token} ({deposit_usd})

Time window: {time_window_human}
TX links: {etherscan_tx_url}

Entity context (include if available):
- Wallet identity: {from_entity_name}
- Swap P&L estimate: {swap_pnl_context}
- Similar historical patterns: {history_summary}

Write a tweet reporting this full cycle.
Rules:
- Report it as a complete sequence, not isolated transactions.
- If source and destination exchange are different, name both.
- If the wallet is identified, name them.
- Do not label it "wash trading" unless you have strong evidence — say "completed a full cycle".
- If swap resulted in a different token being deposited vs withdrawn, highlight the asset rotation.
- End with relevant link.
```

---

### `prompts/pattern_e_cex_defi.txt`

```
A wallet withdrew from a centralized exchange and deployed funds 
into a DeFi protocol (lending, liquidity, staking, etc).

Transaction data:
- Withdrew from: {exchange_name}
- Deployed to: {defi_protocol} ({defi_action})
  (defi_action examples: "as collateral", "into liquidity pool", "for staking", "to borrow against")
- Token: {token_symbol}
- Amount: {formatted_amount}
- USD Value: {formatted_usd}
- Borrowed (if applicable): {borrow_amount} {borrow_token} ({borrow_usd})
- Used borrowed funds for (if applicable): {borrow_use}
- Time: {block_time_human}
- TX: {etherscan_tx_url}

Entity context (include if available):
- Wallet identity: {from_entity_name}
- Existing DeFi positions: {position_context}
- Strategy context: {history_summary}

Write a tweet reporting this DeFi deployment.
Rules:
- For leveraged positions (deposit collateral + borrow + buy), describe the full strategy chain.
  Example format: "deposited 20,000 $ETH into #Aave, borrowed 34M $USDT to buy 20,201 $ETH"
- Use the protocol hashtag: #Aave, #Compound, #Uniswap, #Curve
- If entity is unknown, use short address.
- For leveraged buys, calculate the effective leverage if data allows.
- End with Arkham link if entity_id exists in Arkham, otherwise Etherscan.
```

---

### `prompts/pattern_f_accumulation_series.txt`

```
A wallet has repeatedly withdrawn from centralized exchanges over a 
short time window, indicating a systematic accumulation strategy.

Series data:
- Entity: {from_entity_name}
- Token: {token_symbol}
- Number of withdrawals: {series_count} times in {series_window_days} days
- Total accumulated: {series_total_formatted} {token_symbol} ({series_total_usd})
- Most recent withdrawal: {formatted_amount} ({formatted_usd}) from {exchange_name}
- Average entry price: {avg_entry_price} (if calculable)
- First withdrawal: {series_start_human}
- TX (latest): {etherscan_tx_url}

Entity context:
- Total known holdings: {total_holdings_formatted} {token_symbol}
- Unrealized P&L: {pnl_context}
- Historical context: {history_summary}

Write a tweet reporting this accumulation series.
Rules:
- Lead with the cumulative picture, not just the latest transaction.
- Example lead: "Whale 0x6436 has withdrawn X $TOKEN ($Y) from exchanges over the past Z days"
- Then give the latest action as additional detail.
- Include total holdings if available.
- If P&L data exists, include current gain/loss position.
- This is the most impactful pattern type — give it appropriate weight.
```

---

### `prompts/pattern_g_dormant_activation.txt`

```
A previously inactive wallet has just made a significant transaction 
after a long period of dormancy.

Transaction data:
- Wallet: {entity_name_or_short_address}
- Action: {action_description}
  (examples: "withdrew 15,000 $ETH from Binance", "transferred 50M $USDT to Coinbase")
- Token: {token_symbol}
- Amount: {formatted_amount}
- USD Value: {formatted_usd}
- Time: {block_time_human}
- Days dormant: {days_dormant} days (last active: {last_active_date})
- TX: {etherscan_tx_url}

Entity context (include if available):
- Wallet identity: {entity_name}
- Known holdings: {holdings_context}
- Original accumulation: {accumulation_context}

Write a tweet reporting this dormant wallet activation.
Rules:
- The dormancy period is the hook — lead with it or place it prominently.
  Example: "A wallet dormant for 47 days just..."
  Or: "After 3 months of inactivity, [Entity] just..."
- If wallet belongs to a known entity, name them.
- If the action is a CEX deposit after long dormancy, frame it as a potential selling signal.
- If the action is a CEX withdrawal after dormancy, frame it as renewed accumulation.
- Include last active date for context.
- End with Etherscan or Arkham link.
```

---

## Signal Engine — Full Implementation Detail

### `signal_engine.py` — Complete Class Specification

```python
class SignalEngine:
    """
    Scores FlowEvents and assembles tweet-ready context objects.
    Saves qualifying signals to signal_events table.
    """
    
    def __init__(self, db, entity_manager: EntityManager):
        self.db = db
        self.em = entity_manager
        self.weights = self._load_weights()   # from config or DB
    
    # ─── Main Entry Point ───
    
    def process_flow_event(self, event: FlowEvent) -> Optional[int]:
        """
        Full pipeline for one FlowEvent:
        1. Resolve entities for from/to addresses
        2. Score the event
        3. If score >= PUBLISH_THRESHOLD: assemble context, save signal
        4. If score >= DRAFT_THRESHOLD: generate tweet draft
        5. Return signal_event.id or None if below threshold
        """
        pass
    
    def process_batch(self, events: List[FlowEvent]) -> List[int]:
        """Process a list of FlowEvents. Returns list of created signal IDs."""
        pass
    
    # ─── Scoring ───
    
    def score(self, event: FlowEvent, 
              from_entity: Optional[Entity],
              to_entity: Optional[Entity]) -> Tuple[int, List[str]]:
        """
        Returns (score: int, factors: List[str])
        factors is a human-readable list of what contributed to the score.
        Stored in context_json for transparency.
        Score is clamped to [0, 100].
        
        Example factors output:
        ["+45: known confirmed entity (Jump Trading)",
         "+35: $28.5M transaction (>$20M)",
         "+20: accumulation series (5th withdrawal in 7 days)",
         "-0: no penalties"]
        """
        score = 0
        factors = []
        
        # Entity scoring
        if from_entity and from_entity.is_confirmed:
            score += self.weights['known_entity_confirmed']
            factors.append(f"+{self.weights['known_entity_confirmed']}: confirmed entity ({from_entity.name})")
        elif from_entity:
            score += self.weights['known_entity_inferred']
            factors.append(f"+{self.weights['known_entity_inferred']}: inferred entity ({from_entity.name})")
        else:
            score += self.weights['unknown_entity']  # negative
            factors.append(f"{self.weights['unknown_entity']}: unknown entity")
        
        if from_entity and to_entity:
            score += self.weights['both_entities_known']
        
        # Size scoring (only highest bracket applies)
        usd = event.total_amount_usd
        if usd >= 20_000_000:
            score += self.weights['usd_over_20m']
            factors.append(f"+{self.weights['usd_over_20m']}: transaction >{self._format_usd(usd)}")
        elif usd >= 5_000_000:
            score += self.weights['usd_5m_20m']
            factors.append(f"+{self.weights['usd_5m_20m']}: transaction {self._format_usd(usd)}")
        elif usd >= 1_000_000:
            score += self.weights['usd_1m_5m']
            factors.append(f"+{self.weights['usd_1m_5m']}: transaction {self._format_usd(usd)}")
        elif usd >= 500_000:
            score += self.weights['usd_500k_1m']
            factors.append(f"+{self.weights['usd_500k_1m']}: transaction {self._format_usd(usd)}")
        
        # Pattern-specific scoring
        if event.pattern_type == 'dormant_activation':
            score += self.weights['dormant_activation']
            factors.append(f"+{self.weights['dormant_activation']}: dormant wallet activation")
        
        if event.pattern_type == 'accumulation_series':
            count = event.metadata.get('series_count', 0)
            if count >= 5:
                score += self.weights['accumulation_series_5']
                factors.append(f"+{self.weights['accumulation_series_5']}: accumulation series ({count} withdrawals)")
            elif count >= 3:
                score += self.weights['accumulation_series_3']
                factors.append(f"+{self.weights['accumulation_series_3']}: accumulation series ({count} withdrawals)")
        
        if event.pattern_type in ('cex_dex_cex', 'cex_dex_hold'):
            score += self.weights['dex_then_cex']
            factors.append(f"+{self.weights['dex_then_cex']}: DEX routing detected")
        
        if event.pattern_type == 'cex_defi':
            score += self.weights['defi_deployment']
            factors.append(f"+{self.weights['defi_deployment']}: DeFi protocol deployment")
        
        if event.pattern_type == 'cex_to_cex':
            score += self.weights['routine_cex_to_cex']  # negative weight
            factors.append(f"{self.weights['routine_cex_to_cex']}: routine CEX-to-CEX transfer")
        
        # Penalty: receiver is a deposit wallet
        if event.metadata.get('to_is_deposit_wallet'):
            score += self.weights['deposit_wallet_receiver']  # negative
            factors.append(f"{self.weights['deposit_wallet_receiver']}: receiver is deposit wallet")
        
        # Penalty: low confidence label
        if from_entity and from_entity.confidence < 0.6:
            score += self.weights['low_confidence_label']  # negative
            factors.append(f"{self.weights['low_confidence_label']}: low confidence label")
        
        return max(0, min(100, score)), factors
    
    # ─── Context Assembly ───
    
    def assemble_context(self, event: FlowEvent,
                          from_entity: Optional[Entity],
                          to_entity: Optional[Entity],
                          score: int,
                          score_factors: List[str]) -> dict:
        """
        Build the complete context_json object.
        Every tweet template variable must have a corresponding key here.
        Use None for missing data — never guess or substitute.
        """
        
        # Resolve display names
        from_name = self._resolve_display_name(event.from_address, from_entity)
        to_name = self._resolve_display_name(event.to_address, to_entity)
        
        # Position and P&L (only if entity is known)
        position_data = None
        if from_entity:
            # Get current token price from a price feed or last known price
            current_price = self._get_current_price(event.token_symbol)
            if current_price:
                position_data = self.em.get_entity_position_with_pnl(
                    from_entity.id, event.token_symbol, current_price
                )
        
        # History summary (last 30 days of activity)
        history = []
        if from_entity:
            history = self.em.get_entity_history(from_entity.id, days=30)
        
        # Series data (for accumulation_series pattern)
        series_data = event.metadata.get('series_data', {})
        
        # Build context
        ctx = {
            # Pattern metadata
            'pattern_type':             event.pattern_type,
            'score':                    score,
            'score_factors':            score_factors,
            
            # Addresses
            'from_address':             event.from_address,
            'to_address':               event.to_address,
            'from_address_short':       self._short_address(event.from_address),
            'to_address_short':         self._short_address(event.to_address),
            
            # Entity names
            'from_entity_name':         from_name,
            'to_entity_name':           to_name,
            'exchange_name':            event.metadata.get('exchange_name'),
            'dex_name':                 event.dex_involved,
            'defi_protocol':            event.defi_protocol_involved,
            'defi_action':              event.metadata.get('defi_action'),
            
            # Token and amounts
            'token_symbol':             event.token_symbol,
            'amount':                   event.total_amount,
            'amount_usd':               event.total_amount_usd,
            'formatted_amount':         self._format_token_amount(event.total_amount, event.token_symbol),
            'formatted_usd':            self._format_usd(event.total_amount_usd),
            
            # Time
            'block_time':               event.block_time.isoformat(),
            'block_time_human':         self._humanize_time(event.block_time),
            'last_active_human':        self._humanize_time(
                                            from_entity.last_active_at if from_entity else None
                                        ),
            'last_active_date':         from_entity.last_active_at.strftime('%B %d, %Y') 
                                            if from_entity and from_entity.last_active_at else None,
            
            # Dormancy
            'days_dormant':             event.metadata.get('days_dormant'),
            
            # Swap data (for DEX patterns)
            'swap_in_amount':           event.metadata.get('swap_in_amount'),
            'swap_in_token':            event.metadata.get('swap_in_token'),
            'swap_out_amount':          event.metadata.get('swap_out_amount'),
            'swap_out_token':           event.metadata.get('swap_out_token'),
            
            # Borrow data (for leveraged DeFi patterns)
            'borrow_amount':            event.metadata.get('borrow_amount'),
            'borrow_token':             event.metadata.get('borrow_token'),
            'borrow_usd':               event.metadata.get('borrow_usd'),
            'borrow_use':               event.metadata.get('borrow_use'),
            
            # Position and P&L
            'position_context':         self._format_position_context(position_data),
            'pnl_context':              self._format_pnl_context(position_data),
            'total_holdings_formatted': self._format_holdings(position_data),
            'avg_entry_price':          self._format_price(
                                            position_data.get('avg_buy_price_usd') if position_data else None
                                        ),
            
            # Accumulation series
            'series_count':             series_data.get('count'),
            'series_window_days':       series_data.get('window_days'),
            'series_total_formatted':   self._format_token_amount(
                                            series_data.get('total_amount', 0), event.token_symbol
                                        ),
            'series_total_usd':         self._format_usd(series_data.get('total_usd', 0)),
            'series_start_human':       series_data.get('start_human'),
            
            # History summary (last 3 relevant actions as human string)
            'history_summary':          self._summarize_history(history, event.token_symbol),
            
            # Links
            'etherscan_tx_url':         f"https://etherscan.io/tx/{event.tx_hash}",
            'etherscan_addr_url':       f"https://etherscan.io/address/{event.to_address}",
            'arkham_address_url':       self._build_arkham_url(from_entity, to_entity),
            
            # Raw transaction(s) for audit trail
            'raw_transactions':         event.transactions,
        }
        
        return ctx
    
    # ─── Formatting Helpers ───
    
    def _format_usd(self, amount: Optional[float]) -> Optional[str]:
        """
        None → None
        450000 → "$450K"
        1200000 → "$1.2M"  
        28500000 → "$28.5M"
        1200000000 → "$1.2B"
        """
        if amount is None:
            return None
        if amount >= 1_000_000_000:
            return f"${amount/1_000_000_000:.1f}B"
        if amount >= 1_000_000:
            return f"${amount/1_000_000:.1f}M"
        if amount >= 1_000:
            return f"${amount/1_000:.0f}K"
        return f"${amount:.0f}"
    
    def _format_token_amount(self, amount: Optional[float], symbol: str) -> Optional[str]:
        """
        32919.5 ETH → "32,919 $ETH"
        1500000.0 USDT → "1,500,000 $USDT"
        0.5 BTC → "0.5 $BTC"
        """
        if amount is None:
            return None
        if amount >= 1:
            return f"{amount:,.0f} ${symbol}"
        return f"{amount:.4f} ${symbol}"
    
    def _short_address(self, address: str) -> str:
        """0x466ad88d376ea7fbde... → '0x466a'"""
        return address[:6] if address else address
    
    def _humanize_time(self, dt: Optional[datetime]) -> Optional[str]:
        """
        Convert datetime to human-readable relative time.
        <1h → "X minutes ago"
        1-24h → "X hours ago"  
        1-7 days → "yesterday" / "2 days ago"
        7+ days → "January 15, 2026"
        """
        pass
    
    def _resolve_display_name(self, address: str, 
                               entity: Optional[Entity]) -> str:
        """
        If entity and confirmed: return entity.name ("Jump Trading")
        If entity and not confirmed: return entity.name + "?" ("Suspected Jump Trading")
        If no entity: return short address ("0x466a")
        """
        if entity and entity.is_confirmed:
            return entity.name
        if entity:
            return f"{entity.name} (suspected)"
        return self._short_address(address)
    
    def _format_pnl_context(self, position_data: Optional[dict]) -> Optional[str]:
        """
        Build human P&L string for tweet context.
        Examples:
        "sitting on an unrealized gain of $87M (+31%)"
        "sitting on an unrealized loss of $1.13B (-71%)"
        None if no position data
        """
        if not position_data:
            return None
        pnl = position_data.get('unrealized_pnl_usd')
        pnl_pct = position_data.get('unrealized_pnl_pct')
        if pnl is None:
            return None
        direction = "gain" if pnl >= 0 else "loss"
        sign = "+" if pnl_pct >= 0 else ""
        return f"sitting on an unrealized {direction} of {self._format_usd(abs(pnl))} ({sign}{pnl_pct:.0f}%)"
    
    def _summarize_history(self, history: List[dict], token: str) -> Optional[str]:
        """
        Take last 3 relevant activity log entries for this token.
        Return a compact human summary or None.
        Example: "Previously withdrew 5,000 ETH from Binance on May 28 
                  and deposited into Aave on May 29"
        """
        pass
    
    def _build_arkham_url(self, from_entity: Optional[Entity], 
                           to_entity: Optional[Entity]) -> Optional[str]:
        """
        Return Arkham entity URL if either entity has an arkham_entity_id.
        Prefer from_entity. 
        https://platform.arkhamintelligence.com/explorer/entity/{arkham_entity_id}
        """
        for entity in [from_entity, to_entity]:
            if entity and entity.arkham_entity_id:
                return f"https://platform.arkhamintelligence.com/explorer/entity/{entity.arkham_entity_id}"
        return None
```

---

## Dune Output Format — How to Parse It

The existing Dune query returns these exact columns. The `dune_connector.py`
must handle this schema precisely.

```python
# Expected DataFrame columns from existing Dune query
DUNE_COLUMNS = {
    'block_time':       'datetime64[ns]',    # UTC, parse with pd.to_datetime
    'exchange_wallet':  'str',               # "0x28C6c... (Binance)"
    'receiver':         'str',               # raw hex address  
    'receiver_name':    'str',               # label or raw address (fallback)
    'symbol':           'str',               # 'USDT', 'USDC', 'ETH'
    'amount':           'float64',           # token amount
    'amount_usd':       'float64',           # USD value at block time
    'tx_hash':          'str',               # full 0x... hash
}

# Parse exchange name from exchange_wallet column
# Format is: "0x28C6c06298d514Db089934071355eEB8CC69ddF8 (Binance)"
def parse_exchange_from_wallet_col(wallet_str: str) -> Tuple[str, str]:
    """
    Returns (address, exchange_name)
    "0x28C6c... (Binance)" → ("0x28c6c...", "Binance")
    """
    import re
    match = re.match(r'(0x[a-fA-F0-9]+)\s+\((.+)\)', wallet_str)
    if match:
        return match.group(1).lower(), match.group(2)
    return wallet_str.lower(), 'Unknown'
```

---

## External API Specifications

### Etherscan API

Base URL: `https://api.etherscan.io/api`

**Endpoint 1: Get address name tag**
```python
# Returns the public name tag Etherscan displays for an address
params = {
    'module': 'contract',
    'action': 'getsourcecode',
    'address': address,
    'apikey': ETHERSCAN_API_KEY
}
# Parse: result[0]['ContractName'] for contracts
# For EOAs, use the account label endpoint instead:
params = {
    'module': 'account', 
    'action': 'txlist',
    'address': address,
    'page': 1,
    'offset': 1,
    'apikey': ETHERSCAN_API_KEY
}
# The label is not directly in txlist — use the address info endpoint
```

**Etherscan label lookup — correct approach:**
```python
# Etherscan does not have a direct "get address label" API endpoint.
# The correct approach for getting labels is:

# Option A: Use their public address page scrape (not recommended — brittle)
# Option B: Use Etherscan's address tag from their token holder API
# Option C: Use the ENS reverse lookup for named addresses
# Option D: Use etherscan4.io or etherscan label API if you have Pro access

# For MVP, use this approach:
# 1. Check if address is a contract via eth_getCode
# 2. If contract: get source code, parse ContractName
# 3. If EOA: check ENS reverse record
# 4. Store whatever we get

# Etherscan Pro API endpoint (if available):
# GET https://api.etherscan.io/api?module=account&action=getaddresslabels
# This is NOT in the free tier — design code to handle 403 gracefully

# PRACTICAL MVP APPROACH:
# Use Etherscan's address page as structured data via their 'tokentx' endpoint
# Parse the 'tokenName' from token transfers to infer labels
# This is imperfect but works for known exchange wallets

def etherscan_label_lookup(address: str, api_key: str) -> Optional[dict]:
    """
    Attempt multiple Etherscan strategies.
    Return first non-None result.
    Always handle API errors gracefully — return None on any failure.
    Rate limit: 5 calls/second on free tier. Add time.sleep(0.2) between calls.
    """
    pass
```

**Key Etherscan rate limits:**
- Free tier: 5 calls/second
- Always add `time.sleep(0.2)` between calls
- On 429: exponential backoff starting at 2 seconds
- Daily limit: 100,000 calls on free tier

---

### Arkham Intelligence API

Base URL: `https://api.arkhamintelligence.com`
Docs: `https://codex.arkhamintelligence.com`

```python
# Arkham entity lookup
# GET /intelligence/address/{address}
headers = {
    'API-Key': ARKHAM_API_KEY,
    'Content-Type': 'application/json'
}

# Response structure (simplified):
{
    "address": {
        "address": "0x...",
        "arkhamEntity": {
            "id": "jump-trading",           # ← store as arkham_entity_id
            "name": "Jump Trading",
            "type": "market_maker",
            "website": "https://...",
            "twitter": "JumpCrypto"
        },
        "arkhamLabel": {
            "name": "Jump Trading: Hot Wallet",
            "address": "0x..."
        },
        "chain": "ethereum",
        "isContract": false
    }
}

# Parse this into:
label = response['address']['arkhamLabel']['name']           # specific wallet label
entity_name = response['address']['arkhamEntity']['name']   # parent entity
entity_id = response['address']['arkhamEntity']['id']       # for URL building
entity_type = response['address']['arkhamEntity']['type']   # for entities.entity_type

# Arkham explorer URL for entities:
# https://platform.arkhamintelligence.com/explorer/entity/{arkham_entity_id}

# Arkham explorer URL for addresses:
# https://platform.arkhamintelligence.com/explorer/address/{address}

# Rate limits: 
# Arkham API is aggressive about rate limiting.
# Implement a token bucket: max 10 requests/minute on standard tier.
# Cache all responses — never re-query an address within 24 hours.
```

**Important:** Arkham API requires registration and may have costs at scale. Design the enrichment pipeline so Arkham is optional — the system works without it, just with lower label coverage. Check `config.arkham_api_key` before calling — if None, skip stage silently.

---

## Test Data for Unit Tests

Use these exact transactions in your test suite. They represent realistic
Dune query output rows for each pattern type.

```python
# tests/fixtures.py

MOCK_TRANSACTIONS = {
    
    # Pattern A: CEX withdrawal, holding
    'cex_withdrawal_hold': [
        {
            'block_time': '2026-06-03 14:32:11',
            'exchange_wallet': '0x28c6c06298d514db089934071355eeb8cc69ddf8 (Binance)',
            'receiver': '0xb87e4196c0000000000000000000000000000001',
            'receiver_name': 'Jump Trading: Hot Wallet',
            'symbol': 'ETH',
            'amount': 15000.0,
            'amount_usd': 28500000.0,
            'tx_hash': '0xabc1111111111111111111111111111111111111111111111111111111111111'
        }
    ],
    
    # Pattern B: CEX to CEX
    'cex_to_cex': [
        {
            'block_time': '2026-06-03 10:15:00',
            'exchange_wallet': '0x5041ed759dd4afc3a72b8192c143f72f4724081 (OKX)',
            'receiver': '0xa9d1e08c7793af67e9d92fe308d5697fb81d3e43',  # Coinbase deposit
            'receiver_name': 'Coinbase: Deposit Wallet',
            'symbol': 'USDT',
            'amount': 5000000.0,
            'amount_usd': 5000000.0,
            'tx_hash': '0xbbb2222222222222222222222222222222222222222222222222222222222222'
        }
    ],
    
    # Pattern C: CEX → DEX → Hold
    'cex_dex_hold': [
        {
            'block_time': '2026-06-03 09:00:00',
            'exchange_wallet': '0x28c6c06298d514db089934071355eeb8cc69ddf8 (Binance)',
            'receiver': '0x7a250d5630b4cf539739df2c5dacb4c659f2488d',  # Uniswap V2 router
            'receiver_name': 'Uniswap V2 Router',
            'symbol': 'USDC',
            'amount': 3000000.0,
            'amount_usd': 3000000.0,
            'tx_hash': '0xccc3333333333333333333333333333333333333333333333333333333333333'
        }
    ],
    
    # Pattern E: CEX → DeFi
    'cex_defi': [
        {
            'block_time': '2026-06-03 08:00:00',
            'exchange_wallet': '0x28c6c06298d514db089934071355eeb8cc69ddf8 (Binance)',
            'receiver': '0x466ad88d376ea7fbde1ab5a8db7151579bc90103',  # unknown whale
            'receiver_name': '0x466ad88d376ea7fbde1ab5a8db7151579bc90103',
            'symbol': 'ETH',
            'amount': 20000.0,
            'amount_usd': 38000000.0,
            'tx_hash': '0xddd4444444444444444444444444444444444444444444444444444444444444'
        }
    ],
    
    # Pattern G: Dormant activation
    'dormant_activation': [
        {
            'block_time': '2026-06-03 16:00:00',
            'exchange_wallet': '0x28c6c06298d514db089934071355eeb8cc69ddf8 (Binance)',
            'receiver': '0xdeadbeef0000000000000000000000000000dead',
            'receiver_name': '0xdeadbeef0000000000000000000000000000dead',
            'symbol': 'ETH',
            'amount': 8500.0,
            'amount_usd': 16150000.0,
            'tx_hash': '0xeee5555555555555555555555555555555555555555555555555555555555555'
        }
    ],
}

# Mock entities for testing (pre-seeded in test DB)
MOCK_ENTITIES = [
    {
        'name': 'Jump Trading',
        'entity_type': 'market_maker',
        'is_confirmed': True,
        'confidence': 0.95,
        'arkham_entity_id': 'jump-trading',
    },
    {
        'name': 'Test Whale #1',
        'entity_type': 'whale',
        'is_confirmed': False,
        'confidence': 0.60,
    }
]

MOCK_ADDRESSES = [
    {
        'address': '0xb87e4196c0000000000000000000000000000001',
        'entity_name': 'Jump Trading',
        'best_label': 'Jump Trading: Hot Wallet',
        'best_label_source': 'arkham',
        'address_type': 'hot_wallet',
        'confidence': 0.95,
    }
]
```

---

## Edge Cases to Handle

These specific scenarios must be handled without crashing. Each one has caused
real data quality issues in production onchain intelligence systems.

### Address Normalization
```python
# ALL of these refer to the same address — normalize to lowercase on insert
addresses_that_are_the_same = [
    "0x28C6c06298d514Db089934071355eEB8CC69ddF8",   # checksummed
    "0x28c6c06298d514db089934071355eeb8cc69ddf8",   # lowercase  
    "28c6c06298d514db089934071355eeb8cc69ddf8",     # no 0x prefix (rare but happens)
]

def normalize_address(addr: str) -> str:
    addr = addr.strip().lower()
    if not addr.startswith('0x'):
        addr = '0x' + addr
    return addr
```

### Dune Amount Precision
```python
# Dune returns amounts as floats which can have precision errors
# Always round token amounts to 8 decimal places before storing
# For USD values, round to 2 decimal places
amount = round(float(row['amount']), 8)
amount_usd = round(float(row['amount_usd']), 2)

# Dune may return None/NaN for amount_usd on new/illiquid tokens
# Always handle: if pd.isna(row['amount_usd']): amount_usd = None
```

### Duplicate Transaction Detection
```python
# The same tx_hash can appear multiple times in Dune results
# if a transaction has multiple token transfers.
# Before inserting a signal_event, check:
existing = db.fetch_one(
    "SELECT id FROM signal_events WHERE tx_hash = %s AND pattern_type = %s",
    (tx_hash, pattern_type)
)
if existing:
    # Update rather than insert — don't create duplicate signals
    pass
```

### Missing Block Time
```python
# Dune occasionally returns NULL block_time for very recent blocks
# that haven't fully indexed yet. Handle gracefully:
if pd.isna(row['block_time']):
    block_time = datetime.now(timezone.utc)  # approximate
    logger.warning(f"Missing block_time for tx {row['tx_hash']}, using NOW()")
else:
    block_time = pd.to_datetime(row['block_time']).to_pydatetime()
    if block_time.tzinfo is None:
        block_time = block_time.replace(tzinfo=timezone.utc)
```

### Anthropic API Response Handling
```python
# The Claude API can return content blocks of different types
# Always extract text blocks specifically:
def extract_tweet_from_response(response) -> str:
    for block in response.content:
        if block.type == 'text':
            text = block.text.strip()
            # Remove any preamble Claude might add despite instructions
            # (e.g. "Here is the tweet:" or "Tweet:")
            lines = text.split('\n')
            # Filter out lines that look like preamble
            tweet_lines = [l for l in lines if not l.lower().startswith(('here', 'tweet:', 'draft:'))]
            return '\n'.join(tweet_lines).strip()
    raise ValueError("No text block in Claude response")
```

### Entity Position Arithmetic
```python
# Position tracking must be atomic — use DB transactions
# Never update total_received without updating avg_buy_price in the same transaction

def update_position_on_receive(conn, entity_id: int, token: str, 
                                 amount: float, price_usd: float):
    """
    Atomic position update. Run inside a single DB transaction.
    New avg = (old_total_cost + new_cost) / (old_holdings + new_amount)
    """
    with conn:  # transaction context
        current = db.fetch_one("""
            SELECT total_received, total_sent, total_cost_usd, avg_buy_price_usd
            FROM entity_positions
            WHERE entity_id = %s AND token_symbol = %s
            FOR UPDATE  -- row lock
        """, (entity_id, token))
        
        if current:
            new_total_received = current['total_received'] + amount
            new_total_cost = current['total_cost_usd'] + (amount * price_usd)
            net_holdings = new_total_received - current['total_sent']
            new_avg = new_total_cost / new_total_received if new_total_received > 0 else 0
            
            db.execute("""
                UPDATE entity_positions 
                SET total_received = %s, total_cost_usd = %s, 
                    avg_buy_price_usd = %s, last_tx_at = NOW()
                WHERE entity_id = %s AND token_symbol = %s
            """, (new_total_received, new_total_cost, new_avg, entity_id, token))
        else:
            db.execute("""
                INSERT INTO entity_positions 
                (entity_id, token_symbol, total_received, total_cost_usd, 
                 avg_buy_price_usd, first_tx_at, last_tx_at)
                VALUES (%s, %s, %s, %s, %s, NOW(), NOW())
            """, (entity_id, token, amount, amount * price_usd, price_usd))
```

### Tweet Length Validation
```python
# Twitter counts URLs as 23 characters regardless of actual URL length
# Account for this in length validation

def count_tweet_length(text: str) -> int:
    """Count tweet length accounting for Twitter URL shortening"""
    import re
    url_pattern = r'https?://\S+'
    urls = re.findall(url_pattern, text)
    length = len(text)
    for url in urls:
        length = length - len(url) + 23  # Twitter's t.co shortening
    return length

def validate_tweet_length(text: str) -> bool:
    return count_tweet_length(text) <= 280
```

---

## `main.py` — Complete Specification

```python
"""
Onchain Intelligence Platform — Main Entry Point

Commands:
  run        Run one full pipeline cycle
  schedule   Run on a repeating interval  
  enrich     Process enrichment queue only
  queue      Show draft queue summary
  stats      Print daily statistics

Usage:
  python main.py run [--hours 24] [--min-usd 500000] [--dry-run]
  python main.py schedule [--interval 30]
  python main.py enrich [--batch 20]
  python main.py queue
  python main.py stats [--days 7]
"""

def run_pipeline(hours: int = 24, min_usd: float = 500_000, dry_run: bool = False):
    """
    Full pipeline:
    1. Fetch latest results from Dune (hours lookback, min_usd filter)
    2. Ingest results: create address records, classify flows, score signals
    3. For signals above DRAFT_THRESHOLD: generate tweet drafts
    4. For unknown addresses above a value threshold: queue enrichment
    5. Print summary: X signals created, Y drafts generated, Z addresses queued
    
    dry_run=True: run classification and scoring but do not save to DB or call Claude API
    """
    logger.info(f"Pipeline starting | hours={hours} | min_usd={min_usd} | dry_run={dry_run}")
    
    connector = DuneConnector()
    classifier = FlowClassifier(db, cex_wallets, dex_contracts)
    engine = SignalEngine(db, entity_manager)
    generator = TweetGenerator()
    
    # Step 1: Fetch
    df = connector.fetch_latest(hours=hours, min_usd=min_usd)
    logger.info(f"Dune returned {len(df)} rows")
    
    # Step 2: Classify
    transactions = df.to_dict('records')
    flow_events = classifier.classify(transactions)
    logger.info(f"Classifier found {len(flow_events)} flow events")
    
    # Step 3: Score and save signals
    signal_ids = []
    for event in flow_events:
        if not dry_run:
            signal_id = engine.process_flow_event(event)
            if signal_id:
                signal_ids.append(signal_id)
    
    # Step 4: Generate drafts for qualifying signals
    draft_count = 0
    for signal_id in signal_ids:
        signal = db.fetch_one("SELECT * FROM signal_events WHERE id = %s", (signal_id,))
        if signal['score'] >= config.draft_threshold and not dry_run:
            generator.generate(SignalEvent(**signal))
            draft_count += 1
    
    # Step 5: Queue enrichment for new unknown addresses
    unknown_count = db.fetch_one(
        "SELECT COUNT(*) as c FROM enrichment_jobs WHERE status = 'queued'"
    )['c']
    
    # Summary
    summary = {
        'dune_rows': len(df),
        'flow_events': len(flow_events),
        'signals_created': len(signal_ids),
        'drafts_generated': draft_count,
        'enrichment_queued': unknown_count,
    }
    
    logger.info(f"Pipeline complete: {summary}")
    print_summary_table(summary)
    return summary
```

---

## Logging Configuration

```python
# core/config.py — add this logging setup

import logging
import os

def setup_logging():
    os.makedirs('logs', exist_ok=True)
    
    formatter = logging.Formatter(
        '%(asctime)s | %(levelname)-8s | %(name)-20s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    # File handler — full debug log
    file_handler = logging.FileHandler('logs/onchain_intel.log')
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)
    
    # Console handler — INFO and above
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)
    
    # Root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)

# Call setup_logging() at the top of every entry point (main.py, entity_manager.py, etc)
```

---

## What Gemini Should NOT Do

These are explicit constraints. Do not deviate.

1. **Do not install or use an ORM** (SQLAlchemy, Django ORM, Tortoise, etc). Raw psycopg2 only. The schema has complex queries that ORMs make harder, not easier.

2. **Do not use web frameworks** (Flask, FastAPI, Django). This is a CLI tool. If a web interface is needed later, it will be a separate project.

3. **Do not build transaction history fetching** from Etherscan or a node. That is `wallet_investigator.py`'s job.

4. **Do not build multi-hop tracing**. That is `multi_hop_trace.py`'s job.

5. **Do not hardcode API keys**. All secrets via `.env` only.

6. **Do not create async/await everywhere**. Use sync code with httpx sync client. Async is only justified if you're doing many concurrent API calls, and at MVP scale you are not.

7. **Do not build a price feed**. For token prices, use a simple lookup: maintain a `token_prices` dict that gets updated from CoinGecko's free API at the start of each pipeline run. One API call for all needed prices at startup, not per-transaction lookups.

8. **Do not truncate or summarize the Dune query results**. Process every row.

9. **Do not auto-publish tweets**. The system generates drafts only. Publishing is always a manual human action via `draft_queue.py approve`.

10. **Do not merge entities automatically**. Entity merging is a human CLI action only (`entity_manager.py entity merge`). Automated merging creates data corruption that is hard to recover from.

---

## Deliverables Checklist

Gemini should confirm each item is complete before considering the project done:

- [ ] `db/schema.sql` runs without errors on a clean PostgreSQL 15 instance
- [ ] `db/seeds/known_exchanges.sql` seeds correctly
- [ ] `core/config.py` validates all required env vars and raises clear errors for missing ones
- [ ] `core/database.py` connection pool works and all 4 query helpers work
- [ ] `core/models.py` all dataclasses match DB schema exactly
- [ ] `entity_manager.py` all CLI commands work; all programmatic methods work
- [ ] `flow_classifier.py` correctly classifies all 7 patterns against test fixtures
- [ ] `dune_connector.py` successfully fetches from Dune and returns a DataFrame
- [ ] `signal_engine.py` scorer produces correct scores for test cases; context assembler produces complete context_json with no missing keys
- [ ] All 7 prompt templates exist in `prompts/` and all template variables are defined
- [ ] `tweet_generator.py` calls Claude API, validates output, saves to DB
- [ ] `enrichment.py` Etherscan stage works; Arkham stage gracefully skips if no API key
- [ ] `draft_queue.py` `show` and `review` commands display correctly; `approve/reject` update DB
- [ ] `main.py run` executes full pipeline end-to-end without errors
- [ ] `tests/test_flow_classifier.py` all 7 pattern tests pass
- [ ] `tests/test_signal_engine.py` scoring tests pass
- [ ] `tests/test_tweet_generator.py` generates valid tweet for each pattern
- [ ] `README.md` includes setup instructions, `.env` configuration, and first-run guide