from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List, Dict

@dataclass
class Entity:
    id: Optional[int]
    name: str
    entity_type: str
    description: Optional[str] = None
    is_confirmed: bool = False
    confidence: float = 0.50
    twitter_handle: Optional[str] = None
    website: Optional[str] = None
    arkham_entity_id: Optional[str] = None
    notes: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

@dataclass  
class Address:
    address: str          # always lowercase
    entity_id: Optional[int] = None
    chain: str = 'ethereum'
    best_label: Optional[str] = None
    best_label_source: Optional[str] = None
    address_type: str = 'unknown'
    confidence: float = 0.50
    is_cex_wallet: bool = False
    is_dex_contract: bool = False
    is_defi_contract: bool = False
    needs_review: bool = True
    enriched_at: Optional[datetime] = None
    first_seen_at: Optional[datetime] = None
    last_active_at: Optional[datetime] = None
    notes: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

@dataclass
class SignalEvent:
    id: Optional[int]
    pattern_type: str
    severity: str = 'medium'
    score: int = 0
    tx_hash: Optional[str] = None
    block_time: Optional[datetime] = None
    from_address: Optional[str] = None
    to_address: Optional[str] = None
    token_symbol: Optional[str] = None
    amount: Optional[float] = None
    amount_usd: Optional[float] = None
    sequence_json: Optional[List] = None
    from_entity_id: Optional[int] = None
    to_entity_id: Optional[int] = None
    from_entity_name: Optional[str] = None
    to_entity_name: Optional[str] = None
    context_json: Optional[Dict] = None
    tweet_draft: Optional[str] = None
    tweet_status: str = 'pending'
    rejection_reason: Optional[str] = None
    published_at: Optional[datetime] = None
    published_url: Optional[str] = None
    discovery_source: str = 'dune'
    dune_query_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    chain: str = 'ethereum'

@dataclass
class FlowEvent:
    """Output of flow_classifier.py — input to signal_engine.py"""
    pattern_type: str          # 'cex_withdrawal_hold', 'cex_dex_hold', etc
    transactions: List[dict]   # ordered list of txs in the pattern
    from_address: str
    to_address: str
    from_label: Optional[str]
    to_label: Optional[str]
    token_symbol: str
    total_amount: float
    total_amount_usd: float
    block_time: datetime
    tx_hash: str
    dex_involved: Optional[str] = None          # 'uniswap', 'sushiswap', etc
    defi_protocol_involved: Optional[str] = None # 'aave', 'compound', etc
    metadata: Dict = field(default_factory=dict) # pattern-specific extra data
    chain: str = 'ethereum'
