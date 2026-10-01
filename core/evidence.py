"""Persistence helpers for canonical evidence and provenance links."""

from datetime import datetime
import logging
from typing import Any, Optional

import psycopg2
from psycopg2.extras import Json, RealDictCursor

from core.database import db

logger = logging.getLogger(__name__)


EVIDENCE_STATUSES = frozenset({
    "verified",
    "reported",
    "derived",
    "analyst_confirmed",
    "analyst_rejected",
    "stale",
    "unavailable",
    "contradicted",
})

CONTRADICTION_REVIEW_DISPOSITIONS = frozenset({
    "possible_contradiction_confirmed",
    "not_a_contradiction",
    "needs_follow_up",
})


class EvidenceStore:
    """Write and retrieve append-only evidence records."""

    def __init__(self, database=db):
        self.db = database

    def is_available(self) -> bool:
        """Return whether the additive evidence schema is installed."""
        try:
            row = self.db.fetch_one(
                """
                SELECT
                    to_regclass('public.evidence_records') IS NOT NULL
                    AND to_regclass('public.evidence_links') IS NOT NULL
                    AS available
                """
            )
        except psycopg2.Error as exc:
            logger.warning("Evidence schema availability check failed: %s", exc)
            return False
        return bool(row and row.get("available"))

    def create_record(
        self,
        *,
        evidence_type: str,
        source: str,
        status: str,
        chain: Optional[str] = None,
        address: Optional[str] = None,
        tx_hash: Optional[str] = None,
        source_url: Optional[str] = None,
        observed_at: Optional[datetime] = None,
        retrieved_at: Optional[datetime] = None,
        fresh_until: Optional[datetime] = None,
        content_hash: Optional[str] = None,
        extraction_method: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Insert one source observation and return its database row."""
        normalized_status = status.strip().lower()
        if normalized_status not in EVIDENCE_STATUSES:
            raise ValueError(f"Unsupported evidence status: {status}")
        if (chain is None) != (address is None):
            raise ValueError("chain and address must be provided together")

        normalized_chain = chain.strip().lower() if chain else None
        normalized_address = address.strip().lower() if address else None
        normalized_tx_hash = tx_hash.strip().lower() if tx_hash else None
        params = (
            evidence_type.strip().lower(),
            source.strip().lower(),
            normalized_status,
            normalized_chain,
            normalized_address,
            normalized_tx_hash,
            source_url,
            observed_at,
            retrieved_at,
            fresh_until,
            content_hash,
            extraction_method,
            Json(payload or {}),
            notes,
        )
        return self._insert_record_transaction(params)

    def create_linked_record(
        self,
        *,
        result_type: str,
        result_id: str,
        role: str,
        evidence_type: str,
        source: str,
        status: str,
        chain: Optional[str] = None,
        address: Optional[str] = None,
        tx_hash: Optional[str] = None,
        source_url: Optional[str] = None,
        observed_at: Optional[datetime] = None,
        retrieved_at: Optional[datetime] = None,
        fresh_until: Optional[datetime] = None,
        content_hash: Optional[str] = None,
        extraction_method: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Insert evidence and its result link in one committed transaction."""
        normalized_status = status.strip().lower()
        if normalized_status not in EVIDENCE_STATUSES:
            raise ValueError(f"Unsupported evidence status: {status}")
        if (chain is None) != (address is None):
            raise ValueError("chain and address must be provided together")
        normalized_chain = chain.strip().lower() if chain else None
        normalized_address = address.strip().lower() if address else None
        params = (
            evidence_type.strip().lower(),
            source.strip().lower(),
            normalized_status,
            normalized_chain,
            normalized_address,
            tx_hash.strip().lower() if tx_hash else None,
            source_url,
            observed_at,
            retrieved_at,
            fresh_until,
            content_hash,
            extraction_method,
            Json(payload or {}),
            notes,
        )
        link_params = (
            result_type.strip().lower(),
            result_id,
            role.strip().lower(),
        )
        with self.db.get_connection() as conn:
            try:
                with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                    row = self._insert_record(cursor, params)
                    cursor.execute(
                        """
                        INSERT INTO evidence_links
                            (evidence_id, result_type, result_id, role)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (evidence_id, result_type, result_id, role)
                        DO NOTHING
                        """,
                        (row["id"], *link_params),
                    )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return row

    def _insert_record_transaction(self, params: tuple) -> dict:
        with self.db.get_connection() as conn:
            try:
                with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                    row = self._insert_record(cursor, params)
                conn.commit()
                return row
            except Exception:
                conn.rollback()
                raise

    @staticmethod
    def _insert_record(cursor, params: tuple) -> dict:
        cursor.execute(
            """
            INSERT INTO evidence_records (
                evidence_type, source, status, chain, address, tx_hash,
                source_url, observed_at, retrieved_at, fresh_until,
                content_hash, extraction_method, payload, notes
            ) VALUES (
                %s, %s, %s, %s, %s, %s,
                %s, %s, COALESCE(%s, NOW()), %s,
                %s, %s, %s, %s
            )
            RETURNING *
            """,
            params,
        )
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Evidence insert returned no record")
        return dict(row)

    def _fetch_one_write(self, sql: str, params: tuple) -> Optional[dict]:
        """Run an INSERT/UPDATE ... RETURNING and commit on the same connection."""
        with self.db.get_connection() as conn:
            try:
                with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                    cursor.execute(sql, params)
                    row = cursor.fetchone()
                conn.commit()
                return dict(row) if row else None
            except Exception:
                conn.rollback()
                raise

    def link_to_result(
        self,
        *,
        evidence_id: str,
        result_type: str,
        result_id: str,
        role: str,
    ) -> None:
        """Associate evidence with a result, idempotently."""
        self.db.execute(
            """
            INSERT INTO evidence_links
                (evidence_id, result_type, result_id, role)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (evidence_id, result_type, result_id, role)
            DO NOTHING
            """,
            (
                evidence_id,
                result_type.strip().lower(),
                result_id,
                role.strip().lower(),
            ),
        )

    def list_for_result(self, *, result_type: str, result_id: str) -> list[dict]:
        """Return evidence linked to a result, newest records first."""
        return [
            dict(row)
            for row in self.db.fetch_all(
                """
                SELECT e.*
                FROM evidence_records AS e
                JOIN evidence_links AS l ON l.evidence_id = e.id
                WHERE l.result_type = %s AND l.result_id = %s
                ORDER BY e.retrieved_at DESC, e.created_at DESC
                """,
                (result_type.strip().lower(), result_id),
            )
        ]

    def list_fresh_web_mentions(
        self,
        *,
        chain: str,
        address: str,
    ) -> list[dict]:
        """Return unexpired persisted search mentions for an address."""
        return [
            dict(row)
            for row in self.db.fetch_all(
                """
                SELECT DISTINCT ON (source_url) id, source_url, retrieved_at, payload
                FROM evidence_records
                WHERE evidence_type = 'web_mention'
                  AND source = 'web_search'
                  AND chain = %s
                  AND address = %s
                  AND status = 'reported'
                  AND superseded_at IS NULL
                  AND fresh_until > NOW()
                ORDER BY source_url, retrieved_at DESC
                """,
                (chain.strip().lower(), address.strip().lower()),
            )
        ]

    def list_web_mentions(
        self,
        *,
        evidence_ids: list[str],
        chain: str,
        address: str,
    ) -> list[dict]:
        """Return requested persisted public mentions for the investigated address."""
        if not evidence_ids:
            return []
        rows = self.db.fetch_all(
            """
            SELECT id, payload
            FROM evidence_records
            WHERE id = ANY(%s::uuid[])
              AND evidence_type = 'web_mention'
              AND source = 'web_search'
              AND chain = %s
              AND address = %s
            """,
            (
                [evidence_id.strip().lower() for evidence_id in evidence_ids],
                chain.strip().lower(),
                address.strip().lower(),
            ),
        )
        return [
            {**(row.get("payload") or {}), "evidence_id": str(row["id"])}
            for row in rows
        ]

    def record_web_mention_review(
        self,
        *,
        evidence_id: str,
        chain: str,
        address: str,
        disposition: str,
        notes: Optional[str] = None,
    ) -> Optional[dict]:
        """Append an analyst disposition only for this address's web evidence."""
        if disposition not in {"relevant", "not_relevant", "needs_follow_up"}:
            raise ValueError(f"Unsupported evidence disposition: {disposition}")
        return self._fetch_one_write(
            """
            INSERT INTO evidence_reviews (evidence_id, disposition, notes)
            SELECT id, %s, %s
            FROM evidence_records
            WHERE id = %s
              AND evidence_type = 'web_mention'
              AND chain = %s
              AND address = %s
            RETURNING id, evidence_id, disposition, reviewer, notes, reviewed_at
            """,
            (
                disposition,
                notes,
                evidence_id,
                chain.strip().lower(),
                address.strip().lower(),
            ),
        )

    def record_web_contradiction_review(
        self,
        *,
        evidence_a: str,
        evidence_b: str,
        chain: str,
        address: str,
        disposition: str,
        result_id: Optional[str] = None,
        case_id: Optional[int] = None,
        notes: Optional[str] = None,
    ) -> Optional[dict]:
        """Append an analyst decision for two web mentions on one subject."""
        normalized_disposition = disposition.strip().lower()
        if normalized_disposition not in CONTRADICTION_REVIEW_DISPOSITIONS:
            raise ValueError(
                f"Unsupported contradiction review disposition: {disposition}"
            )
        normalized_evidence_a, normalized_evidence_b = sorted((
            evidence_a.strip().lower(),
            evidence_b.strip().lower(),
        ))
        if normalized_evidence_a == normalized_evidence_b:
            raise ValueError("Contradiction review requires two distinct evidence records")
        normalized_chain = chain.strip().lower()
        normalized_address = address.strip().lower()
        return self._fetch_one_write(
            """
            INSERT INTO evidence_contradiction_reviews (
                chain, address, evidence_a, evidence_b, disposition,
                result_id, case_id, notes
            )
            SELECT %s, %s, %s, %s, %s, %s, %s, %s
            WHERE EXISTS (
                SELECT 1
                FROM evidence_records
                WHERE id = %s
                  AND evidence_type = 'web_mention'
                  AND source = 'web_search'
                  AND chain = %s
                  AND address = %s
            )
              AND EXISTS (
                SELECT 1
                FROM evidence_records
                WHERE id = %s
                  AND evidence_type = 'web_mention'
                  AND source = 'web_search'
                  AND chain = %s
                  AND address = %s
            )
            RETURNING *
            """,
            (
                normalized_chain,
                normalized_address,
                normalized_evidence_a,
                normalized_evidence_b,
                normalized_disposition,
                result_id,
                case_id,
                notes,
                normalized_evidence_a,
                normalized_chain,
                normalized_address,
                normalized_evidence_b,
                normalized_chain,
                normalized_address,
            ),
        )

    def list_latest_web_contradiction_reviews(
        self,
        *,
        evidence_pairs: list[tuple[str, str]],
        chain: str,
        address: str,
    ) -> list[dict]:
        """Return latest append-only decisions for requested source pairs."""
        normalized_pairs = [
            tuple(sorted((evidence_a.strip().lower(), evidence_b.strip().lower())))
            for evidence_a, evidence_b in evidence_pairs
            if evidence_a.strip() and evidence_b.strip()
        ]
        if not normalized_pairs:
            return []
        rows = self.db.fetch_all(
            """
            WITH requested_pairs AS (
                SELECT *
                FROM unnest(%s::uuid[], %s::uuid[])
                    AS pair(evidence_a, evidence_b)
            )
            SELECT DISTINCT ON (review.evidence_a, review.evidence_b)
                review.*
            FROM evidence_contradiction_reviews AS review
            JOIN requested_pairs
              ON requested_pairs.evidence_a = review.evidence_a
             AND requested_pairs.evidence_b = review.evidence_b
            WHERE review.chain = %s
              AND review.address = %s
            ORDER BY review.evidence_a, review.evidence_b,
                     review.reviewed_at DESC, review.id DESC
            """,
            (
                [pair[0] for pair in normalized_pairs],
                [pair[1] for pair in normalized_pairs],
                chain.strip().lower(),
                address.strip().lower(),
            ),
        )
        return [dict(row) for row in rows]

    def list_latest_web_mention_reviews(
        self,
        evidence_ids: list[str],
    ) -> list[dict]:
        """Return latest dispositions for a set of source mentions."""
        if not evidence_ids:
            return []
        return [
            dict(row)
            for row in self.db.fetch_all(
                """
                SELECT DISTINCT ON (evidence_id)
                    evidence_id, disposition, reviewer, notes, reviewed_at
                FROM evidence_reviews
                WHERE evidence_id = ANY(%s::uuid[])
                ORDER BY evidence_id, reviewed_at DESC
                """,
                (evidence_ids,),
            )
        ]


def persist_result_evidence(
    *,
    result_type: str,
    result_id: str,
    chain: Optional[str] = None,
    address: Optional[str] = None,
    payload: Optional[dict[str, Any]] = None,
    source: str = "system",
    evidence_type: str = "derived",
    status: str = "derived",
    database=None,
) -> Optional[str]:
    """Persist result provenance if the evidence schema is available.

    Returns the evidence id on success, otherwise None. No exception escapes:
    callers can treat missing schema or DB failure as an unavailable provenance
    state rather than a hard failure.
    """
    store = EvidenceStore(database or db)
    if not store.is_available():
        return None
    try:
        record = store.create_linked_record(
            result_type=result_type,
            result_id=result_id,
            role="supporting",
            evidence_type=evidence_type,
            source=source,
            status=status,
            chain=chain,
            address=address,
            payload=payload or {},
        )
        return str(record["id"])
    except Exception as exc:  # pragma: no cover - fail-safe boundary
        logger.warning("Evidence persistence failed for %s/%s: %s", result_type, result_id, exc)
        return None
