# CHANGE LOG
# 2026-06-17  NEW: FunderHeuristic — Stage 4 in enrich_address(): checks first
#             inbound tx against KNOWN_CEX_DEPOSIT_FUNDERS when stages 1-3 find
#             nothing and getsourcecode confirmed EOA. Sets is_cex_wallet=TRUE
#             on match. Source 'funder_heuristic' slots between 'etherscan' and
#             'arkham' in _resolve_best_label priority: precise, low-false-positive
#             heuristic, not as authoritative as a named Etherscan tag.
#             chainid=1 only (same N-2 limitation as existing _etherscan_lookup).
#             Early-exit guard skips investigator-labeled addresses before any
#             API call is made.

import time
import logging
from datetime import datetime, timezone
from typing import Optional, List, Dict, Tuple
import httpx
from core.config import config
from core.database import db
from core.models import Address
from flow_classifier import KNOWN_CEX_DEPOSIT_FUNDERS  # NEW: FunderHeuristic

logger = logging.getLogger(__name__)

SOURCE_CONFIDENCE = {
    'etherscan_tag':    0.90,   # Etherscan public name tag = high quality
    'funder_heuristic': 0.80,   # NEW: FunderHeuristic — precise, low false-positive
    'arkham_entity':    0.85,   # Arkham entity mapping
    'dune_label':       0.65,   # Dune community labels = moderate
    'investigator':     0.95,   # Manual confirmation = highest
    'inferred':         0.40,   # Behavioral inference = low
}

class Enricher:
    """
    Enriches unknown addresses using external APIs (Etherscan, Arkham).
    Manages a job queue and respects API rate limits.
    """

    def __init__(self):
        self.http_client = httpx.Client(timeout=10.0)
        self.etherscan_last_call = 0
        self.arkham_last_call = 0
        # For Arkham token bucket (10 requests per minute)
        self.arkham_tokens = 10
        self.arkham_last_refill = time.time()

    def _wait_for_etherscan(self):
        """Etherscan free tier: 5 calls/sec (0.2s between calls)"""
        elapsed = time.time() - self.etherscan_last_call
        if elapsed < 0.2:
            time.sleep(0.2 - elapsed)
        self.etherscan_last_call = time.time()

    def _wait_for_arkham(self):
        """Arkham: 10 calls per minute"""
        now = time.time()
        # Refill tokens
        refill_amount = (now - self.arkham_last_refill) * (10 / 60)
        self.arkham_tokens = min(10, self.arkham_tokens + refill_amount)
        self.arkham_last_refill = now

        if self.arkham_tokens < 1:
            wait_time = (1 - self.arkham_tokens) / (10 / 60)
            logger.info(f"Arkham rate limit reached. Waiting {wait_time:.2f}s")
            time.sleep(wait_time)
            # Recursively call to ensure refilled
            return self._wait_for_arkham()
        
        self.arkham_tokens -= 1

    def enrich_address(self, address: str, chain: str = "ethereum") -> dict:
        """
        Run all enrichment stages for one address.
        Returns summary of findings.
        Stage order: Dune → Etherscan → Arkham → FunderHeuristic
        """
        address = address.lower()
        chain = chain.strip().lower()

        # NEW: FunderHeuristic — skip addresses already confirmed by investigator.
        # Investigator labels are highest-priority; automated enrichment must not
        # overwrite them and must not spend API calls on them.
        _existing = db.fetch_one(
            "SELECT best_label_source FROM addresses WHERE address = %s AND chain = %s",
            (address, chain)
        )
        if _existing and _existing.get('best_label_source') == 'investigator':
            logger.debug(f"Skipping enrichment for {address}: investigator label present")
            return {}

        findings = []

        # Stage 1: Dune label expansion
        # NOTE: Dune labels are ingested at pipeline time via dune_connector.py
        # and stored in address_labels with source='dune'. This stage queries
        # those already-stored labels rather than making a live Dune API call.
        dune_labels = self._get_existing_dune_labels(address, chain)
        findings.extend(dune_labels)

        # Stage 2: Etherscan lookup
        if config.etherscan_api_key:
            eth_label = self._etherscan_lookup(address, chain)
            if eth_label:
                findings.append(eth_label)

        # Stage 3: Arkham lookup
        if config.arkham_api_key:
            ark_label = self._arkham_lookup(address)
            if ark_label:
                findings.append(ark_label)

        # Stage 4: Funder heuristic  # NEW: FunderHeuristic
        # Only runs when stages 1-3 produced no finding AND Etherscan confirmed
        # the address is an EOA via getsourcecode (stage 2). Adds exactly ONE
        # Etherscan txlist call per unlabeled EOA. chainid=1 only.
        if (not findings
                and chain == "ethereum"
                and getattr(self, '_eth_confirmed_eoa', False)
                and config.etherscan_api_key):
            funder_label = self._funder_heuristic_lookup(address)
            if funder_label:
                findings.append(funder_label)

        if findings:
            best = self._resolve_best_label(findings)
            self._update_db_with_findings(address, best, findings, chain=chain)
            return best

        return {}

    def process_queue(self, batch_size: int = 20):
        """
        Process a batch of addresses from enrichment_jobs.
        """
        jobs = db.fetch_all("""
            SELECT id, address, chain FROM enrichment_jobs
            WHERE status = 'queued' 
            ORDER BY priority DESC, queued_at ASC
            LIMIT %s
        """, (batch_size,))

        if not jobs:
            return

        logger.info(f"Processing enrichment queue: {len(jobs)} jobs")

        for job in jobs:
            job_id = job['id']
            address = job['address']
            chain = (job.get('chain') or "ethereum").strip().lower()

            db.execute("UPDATE enrichment_jobs SET status = 'running', started_at = NOW() WHERE id = %s", (job_id,))
            
            try:
                best_label = self.enrich_address(address, chain=chain)
                
                status = 'completed' if best_label else 'skipped'
                db.execute("""
                    UPDATE enrichment_jobs 
                    SET status = %s, completed_at = NOW() 
                    WHERE id = %s
                """, (status, job_id))
                
                if best_label:
                    logger.info(f"Enriched {address}: {best_label['label']} ({best_label['source']})")
                else:
                    logger.info(f"No enrichment found for {address}")

            except Exception as e:
                logger.error(f"Failed to enrich {address}: {e}")
                db.execute("""
                    UPDATE enrichment_jobs 
                    SET status = 'failed', error_message = %s, completed_at = NOW() 
                    WHERE id = %s
                """, (str(e), job_id))

    def _get_existing_dune_labels(self, address: str, chain: str = "ethereum") -> list:
        """
        Retrieve any Dune-sourced labels already stored for this address.
        These are written by dune_connector.py at ingest time.
        Returns list of label dicts compatible with _resolve_best_label().
        """
        try:
            with db.get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """SELECT label, confidence FROM address_labels
                           WHERE address = %s AND chain = %s AND source = 'dune'
                           AND is_active = TRUE""",
                        (address.lower(), chain.strip().lower())
                    )
                    return [
                        {
                            "label": r[0],
                            "confidence": float(r[1]) if r[1] else 0.65,
                            "source": "dune",
                            "category": None,
                            "raw_response": None,
                        }
                        for r in cur.fetchall()
                    ]
        except Exception as e:
            logger.warning(f"Dune label lookup error for {address}: {e}")
            return []

    def _etherscan_lookup(self, address: str, chain: str = "ethereum") -> Optional[dict]:
        """
        Look up address label on Etherscan using the V2 API (chainid parameter).
        Etherscan calls are restricted to the chains available on the free plan.
        Sets self._eth_confirmed_eoa = True when getsourcecode returns status=1
        with an empty ContractName (confirmed EOA). Used by Stage 4 gate.
        """
        self._eth_confirmed_eoa = False  # NEW: FunderHeuristic — reset each call
        chain_ids = {"ethereum": 1, "polygon": 137, "arbitrum": 42161}
        chain_id = chain_ids.get(chain.strip().lower())
        if chain_id is None:
            logger.info("Skipping Etherscan enrichment for unsupported chain %s", chain)
            return None
        self._wait_for_etherscan()
        try:
            url = "https://api.etherscan.io/v2/api"
            params = {
                "chainid": chain_id,
                "module": "contract",
                "action": "getsourcecode",
                "address": address,
                "apikey": config.etherscan_api_key
            }
            resp = self.http_client.get(url, params=params)
            data = resp.json()

            if data['status'] == '1' and data['result'] and data['result'][0]['ContractName']:
                name = data['result'][0]['ContractName']
                return {
                    'label': name,
                    'source': 'etherscan',
                    'category': 'contract',
                    'confidence': SOURCE_CONFIDENCE['etherscan_tag'],
                    'raw_response': data
                }
            elif data['status'] == '1' and data['result']:
                # getsourcecode returned status=1 but no ContractName → confirmed EOA
                self._eth_confirmed_eoa = True  # NEW: FunderHeuristic
        except Exception as e:  # intentionally broad: covers unguarded data['status']/data['result'][0]['ContractName'] accesses; confirmed safe R4/R5
            logger.warning(f"Etherscan lookup error for {address}: {e}")

        return None

    def _arkham_lookup(self, address: str) -> Optional[dict]:
        """
        Look up address on Arkham.
        """
        self._wait_for_arkham()
        try:
            url = f"https://api.arkhamintelligence.com/intelligence/address/{address}"
            headers = {"API-Key": config.arkham_api_key}
            resp = self.http_client.get(url, headers=headers)
            
            if resp.status_code == 200:
                data = resp.json()
                # Brief part 2 shows response structure
                arkham_entity = data.get('arkhamEntity')
                arkham_label = data.get('arkhamLabel')
                
                if arkham_entity or arkham_label:
                    # NEW: ArkhamLabelSafe — use .get() so missing 'name' falls
                    # through to the entity fallback instead of raising KeyError.
                    label = (
                        (arkham_label.get('name') if arkham_label else None)
                        or (arkham_entity.get('name') if arkham_entity else None)
                    )
                    if not label:
                        return None
                    return {
                        'label': label,
                        'source': 'arkham',
                        'category': arkham_entity.get('type') if arkham_entity else 'unknown',
                        'confidence': SOURCE_CONFIDENCE['arkham_entity'],
                        'arkham_entity_id': arkham_entity.get('id') if arkham_entity else None,
                        'raw_response': data
                    }
            elif resp.status_code == 403:
                logger.error("Arkham API 403 Forbidden. Check API key or permissions.")
            elif resp.status_code == 429:
                logger.warning("Arkham API 429 Rate Limit. Backing off.")
                time.sleep(5)
        except Exception as e:
            logger.warning(f"Arkham lookup error for {address}: {e}")
            
        return None

    def _funder_heuristic_lookup(self, address: str) -> Optional[dict]:  # NEW: FunderHeuristic
        """
        Stage 4: checks whether the address's first-ever inbound tx came from a
        known CEX deposit-address funder (KNOWN_CEX_DEPOSIT_FUNDERS). One cheap
        Etherscan txlist call — page=1, offset=1, sort=asc — returns only the
        first tx. chainid=1 (Ethereum mainnet) only; same N-2 limitation as
        _etherscan_lookup (enrichment_jobs has no chain column yet).
        """
        self._wait_for_etherscan()
        try:
            params = {
                "chainid": 1,
                "module": "account",
                "action": "txlist",
                "address": address,
                "sort": "asc",
                "page": 1,
                "offset": 1,
                "apikey": config.etherscan_api_key,
            }
            resp = self.http_client.get("https://api.etherscan.io/v2/api", params=params)
            data = resp.json()
            if data.get('status') == '1' and data.get('result'):
                first_tx_from = data['result'][0].get('from', '').lower()
                if first_tx_from in KNOWN_CEX_DEPOSIT_FUNDERS:
                    return {
                        'label': 'Likely CEX Deposit Address (funder-confirmed)',
                        'source': 'funder_heuristic',
                        'category': 'cex_deposit',
                        'confidence': SOURCE_CONFIDENCE['funder_heuristic'],
                        'is_cex_wallet': True,
                        'raw_response': None,  # txlist payload not needed for replay
                    }
        except Exception as e:
            logger.warning(f"Funder heuristic lookup error for {address}: {e}")
        return None

    def _resolve_best_label(self, findings: List[dict]) -> dict:
        """
        Prioritize: investigator > etherscan > lookonchain > funder_heuristic > arkham > dune > inferred
        funder_heuristic slots between etherscan and arkham: precise and low-false-positive
        but not as authoritative as a named Etherscan public tag.
        lookonchain is a manually-verified third-party label (ManualLabelling); it ranks
        above arkham (also third-party but less manually verified per entry) and above dune
        bulk imports, but below a named Etherscan public tag.
        """
        priority = ['investigator', 'etherscan', 'lookonchain', 'funder_heuristic', 'arkham', 'dune', 'inferred']
        
        # Sort findings by priority list index
        findings.sort(key=lambda x: priority.index(x['source']) if x['source'] in priority else 99)
        return findings[0]

    def _update_db_with_findings(
        self,
        address: str,
        best: dict,
        all_findings: List[dict],
        chain: str = "ethereum",
    ):
        """
        Update addresses and address_labels tables.
        """
        # 1. Insert all findings into address_labels.
        # Deactivate any existing active label from the same source first,
        # then insert the new label as active. Old labels are retained with
        # is_active=FALSE for audit purposes — never deleted.
        for f in all_findings:
            raw = f.get('raw_response')
            db.execute(
                """UPDATE address_labels SET is_active = FALSE
                   WHERE address = %s AND chain = %s AND source = %s AND is_active = TRUE""",
                (address, chain, f['source'])
            )
            db.execute(
                """INSERT INTO address_labels
                   (chain, address, label, source, category, confidence, raw_response,
                    is_active, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, TRUE, NOW())""",
                (chain, address, f['label'], f['source'], f.get('category'),
                 f['confidence'], raw)
            )

        # 2. Update the address record with the best label
        db.execute("""
            UPDATE addresses
            SET best_label = %s,
                best_label_source = %s,
                confidence = %s,
                enriched_at = NOW(),
                needs_review = FALSE
            WHERE address = %s AND chain = %s
        """, (best['label'], best['source'], best['confidence'], address, chain))

        # NEW: FunderHeuristic — set is_cex_wallet when the best finding asserts it.
        # Direct UPDATE mirrors the investigator-add path used in entity_manager.
        if best.get('is_cex_wallet'):
            db.execute(
                "UPDATE addresses SET is_cex_wallet = TRUE WHERE address = %s AND chain = %s",
                (address, chain)
            )

        # 3. If Arkham entity data exists, potentially create/link entity
        if best.get('source') == 'arkham' and best.get('arkham_entity_id'):
            # This logic might be better in EntityManager, but we'll do a basic version here
            # to ensure entities are created.
            entity_id = self._get_or_create_entity(best['label'], best['category'], best['arkham_entity_id'])
            if entity_id:
                db.execute(
                    "UPDATE addresses SET entity_id = %s WHERE address = %s AND chain = %s",
                    (entity_id, address, chain),
                )

    def _get_or_create_entity(self, name: str, entity_type: str, arkham_id: str) -> Optional[int]:
        """
        Find existing entity by Arkham ID or name, otherwise create.
        """
        # Check by arkham_entity_id
        row = db.fetch_one("SELECT id FROM entities WHERE arkham_entity_id = %s", (arkham_id,))
        if row:
            return row['id']
        
        # Check by exact name
        row = db.fetch_one("SELECT id FROM entities WHERE name = %s", (name,))
        if row:
            db.execute("UPDATE entities SET arkham_entity_id = %s WHERE id = %s", (arkham_id, row['id']))
            return row['id']
        
        # Create new
        res = db.fetch_one("""
            INSERT INTO entities (name, entity_type, arkham_entity_id, confidence)
            VALUES (%s, %s, %s, %s) RETURNING id
        """, (name, entity_type or 'unknown', arkham_id, SOURCE_CONFIDENCE['arkham_entity']))
        return res['id']

# Alias for import compatibility
AddressEnricher = Enricher

if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO)
    enricher = Enricher()
    if len(sys.argv) > 1:
        addr = sys.argv[1]
        print(f"Enriching {addr}...")
        result = enricher.enrich_address(addr)
        print(f"Result: {result}")
    else:
        print("Processing queue...")
        enricher.process_queue()
