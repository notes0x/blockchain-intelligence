import time
import logging
from datetime import datetime, timezone
from typing import Optional, List, Dict, Tuple
import httpx
from core.config import config
from core.database import db
from core.models import Address

logger = logging.getLogger(__name__)

SOURCE_CONFIDENCE = {
    'etherscan_tag':    0.90,   # Etherscan public name tag = high quality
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

    def enrich_address(self, address: str) -> dict:
        """
        Run all enrichment stages for one address.
        Returns summary of findings.
        Stage order: Dune → Etherscan → Arkham → CEX/DEX check
        """
        address = address.lower()
        findings = []

        # Stage 1: Dune label expansion
        # NOTE: Dune labels are ingested at pipeline time via dune_connector.py
        # and stored in address_labels with source='dune'. This stage queries
        # those already-stored labels rather than making a live Dune API call.
        dune_labels = self._get_existing_dune_labels(address)
        findings.extend(dune_labels)

        # Stage 2: Etherscan lookup
        if config.etherscan_api_key:
            eth_label = self._etherscan_lookup(address)
            if eth_label:
                findings.append(eth_label)

        # Stage 3: Arkham lookup
        if config.arkham_api_key:
            ark_label = self._arkham_lookup(address)
            if ark_label:
                findings.append(ark_label)

        # Stage 4: CEX/DEX check (handled by flow classifier/entity manager)

        if findings:
            best = self._resolve_best_label(findings)
            self._update_db_with_findings(address, best, findings)
            return best

        return {}

    def process_queue(self, batch_size: int = 20):
        """
        Process a batch of addresses from enrichment_jobs.
        """
        jobs = db.fetch_all("""
            SELECT id, address FROM enrichment_jobs 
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

            db.execute("UPDATE enrichment_jobs SET status = 'running', started_at = NOW() WHERE id = %s", (job_id,))
            
            try:
                best_label = self.enrich_address(address)
                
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

    def _get_existing_dune_labels(self, address: str) -> list:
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
                           WHERE address = %s AND source = 'dune'
                           AND is_active = TRUE""",
                        (address.lower(),)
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

    def _etherscan_lookup(self, address: str) -> Optional[dict]:
        """
        Look up address label on Etherscan using the V2 API (chainid parameter).
        Defaults to Ethereum mainnet (chainid=1) since Enricher.enrich_address()
        does not currently receive a chain argument. P2 follow-up: thread chain
        context through from enrichment_jobs if a chain column is added there.
        """
        self._wait_for_etherscan()
        try:
            url = "https://api.etherscan.io/v2/api"
            params = {
                "chainid": 1,  # Ethereum mainnet default; see docstring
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

    def _resolve_best_label(self, findings: List[dict]) -> dict:
        """
        Prioritize: investigator > etherscan > arkham > dune > inferred
        """
        priority = ['investigator', 'etherscan', 'arkham', 'dune', 'inferred']
        
        # Sort findings by priority list index
        findings.sort(key=lambda x: priority.index(x['source']) if x['source'] in priority else 99)
        return findings[0]

    def _update_db_with_findings(self, address: str, best: dict, all_findings: List[dict]):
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
                   WHERE address = %s AND source = %s AND is_active = TRUE""",
                (address, f['source'])
            )
            db.execute(
                """INSERT INTO address_labels
                   (address, label, source, category, confidence, raw_response,
                    is_active, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s, TRUE, NOW())""",
                (address, f['label'], f['source'], f.get('category'),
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
            WHERE address = %s
        """, (best['label'], best['source'], best['confidence'], address))

        # 3. If Arkham entity data exists, potentially create/link entity
        if best.get('source') == 'arkham' and best.get('arkham_entity_id'):
            # This logic might be better in EntityManager, but we'll do a basic version here
            # to ensure entities are created.
            entity_id = self._get_or_create_entity(best['label'], best['category'], best['arkham_entity_id'])
            if entity_id:
                db.execute("UPDATE addresses SET entity_id = %s WHERE address = %s", (entity_id, address))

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
