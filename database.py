"""SQLite database layer for Voice Khata Smart Customer Ledger.

Supports two independent non-negative customer balances:
  - outstanding_paise: money the customer owes the shopkeeper (>= 0)
  - advance_paise: customer advance/wallet balance held by the shopkeeper (>= 0)

Uses parameterized queries, integer paise for all monetary amounts,
immutable audit transaction rows, atomic transactions, and batch_id idempotency.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from business_db import init_business_tables
from customer_identity import (
    clean_display_name,
    find_duplicate_customer_candidates,
    normalize_for_matching,
    resolve_customer_from_records,
)

DEFAULT_DB_PATH = os.environ.get("VOICE_KHATA_DB", "voice_khata.db")

LEGACY_TRANSACTION_TYPES = ("credit", "payment", "opening_balance")
STRUCTURED_TRANSACTION_TYPES = (
    "CREDIT_PURCHASE",
    "PAYMENT",
    "ADVANCE_DEPOSIT",
    "ADVANCE_ADJUSTMENT",
    "FRACTIONAL_PAYMENT",
)
VALID_TRANSACTION_TYPES = LEGACY_TRANSACTION_TYPES + STRUCTURED_TRANSACTION_TYPES

CREDIT_TYPES = ("credit", "CREDIT_PURCHASE")
PAYMENT_TYPES = ("payment", "PAYMENT", "FRACTIONAL_PAYMENT")


class DatabaseError(Exception):
    """Base exception for database layer errors."""


class DuplicateBatchError(DatabaseError):
    """Raised when attempting to save a batch_id that was already committed."""


class DuplicateTransactionError(DatabaseError):
    """Raised when a matching transaction was very recently saved."""


class CustomerAlreadyExistsError(DatabaseError):
    """Raised when manually adding a customer that already exists."""


class CustomerNotFoundError(DatabaseError):
    """Raised when a referenced customer does not exist."""


class AliasConflictError(DatabaseError):
    """Raised when an alias conflicts with another customer without explicit resolution."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def normalize_customer_name(name: str) -> str:
    """Apply Unicode NFC normalization and collapse extra whitespace for display."""
    return clean_display_name(name)


@contextmanager
def get_connection(db_path: str | Path = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection with foreign keys and Row factory enabled."""
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        yield conn
    except sqlite3.Error as exc:
        raise DatabaseError(f"Database operation failed: {exc}") from exc
    finally:
        if conn is not None:
            conn.close()


def _create_transactions_table_sql(table_name: str = "transactions") -> str:
    return f"""
        CREATE TABLE IF NOT EXISTS {table_name} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            type TEXT NOT NULL CHECK (
                type IN (
                    'credit', 'payment', 'opening_balance',
                    'CREDIT_PURCHASE', 'PAYMENT', 'ADVANCE_DEPOSIT',
                    'ADVANCE_ADJUSTMENT', 'FRACTIONAL_PAYMENT'
                )
            ),
            amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
            extracted_customer_name TEXT NOT NULL DEFAULT '',
            source_transcript TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            amount_type TEXT NOT NULL DEFAULT 'EXACT' CHECK (amount_type IN ('EXACT', 'FRACTION')),
            numerator INTEGER,
            denominator INTEGER,
            fraction_base TEXT,
            payment_allocated_paise INTEGER NOT NULL DEFAULT 0,
            advance_adjustment_paise INTEGER NOT NULL DEFAULT 0,
            resulting_outstanding_paise INTEGER NOT NULL DEFAULT 0,
            resulting_advance_paise INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            batch_id TEXT NOT NULL,
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE RESTRICT
        );
    """


def _apply_step_to_balances(
    outstanding: int,
    advance: int,
    tx_type: str,
    amount_paise: int,
) -> dict[str, int]:
    """Deterministic two-bucket accounting transition in integer paise.

    Both outstanding and advance are guaranteed >= 0.
    """
    if amount_paise <= 0:
        raise ValueError("Transaction amount must be positive.")

    payment_allocated = 0
    advance_used = 0
    advance_added = 0

    if tx_type == "opening_balance":
        outstanding += amount_paise
    elif tx_type in CREDIT_TYPES:
        advance_used = min(advance, amount_paise)
        advance -= advance_used
        unpaid = amount_paise - advance_used
        outstanding += unpaid
    elif tx_type in PAYMENT_TYPES:
        payment_allocated = min(outstanding, amount_paise)
        outstanding -= payment_allocated
        advance_added = amount_paise - payment_allocated
        advance += advance_added
    elif tx_type == "ADVANCE_DEPOSIT":
        advance_added = amount_paise
        advance += advance_added
    elif tx_type == "ADVANCE_ADJUSTMENT":
        if amount_paise > advance:
            raise ValueError(
                f"Cannot adjust {amount_paise} paise from advance: only {advance} paise available."
            )
        advance_used = amount_paise
        advance -= advance_used
        payment_allocated = min(outstanding, advance_used)
        outstanding -= payment_allocated
    else:
        raise ValueError(f"Unsupported transaction type: '{tx_type}'.")

    if outstanding < 0 or advance < 0:
        raise ValueError("Accounting invariant violated: negative balance.")

    return {
        "outstanding_paise": outstanding,
        "advance_paise": advance,
        "payment_allocated_paise": payment_allocated,
        "advance_used_paise": advance_used,
        "advance_added_paise": advance_added,
        "advance_adjustment_paise": advance_added - advance_used,
    }


def _reconcile_customer_in_conn(conn: sqlite3.Connection, customer_id: int) -> tuple[int, int]:
    """Replay immutable ledger rows in chronological order to verify/sync customer balances."""
    rows = conn.execute(
        """
        SELECT id, type, amount_paise, payment_allocated_paise,
               advance_adjustment_paise, resulting_outstanding_paise, resulting_advance_paise
        FROM transactions
        WHERE customer_id = ?
        ORDER BY id ASC
        """,
        (customer_id,),
    ).fetchall()

    outstanding = 0
    advance = 0
    for row in rows:
        step = _apply_step_to_balances(
            outstanding=outstanding,
            advance=advance,
            tx_type=str(row["type"]),
            amount_paise=int(row["amount_paise"]),
        )
        outstanding = step["outstanding_paise"]
        advance = step["advance_paise"]

        if (
            int(row["payment_allocated_paise"]) != step["payment_allocated_paise"]
            or int(row["advance_adjustment_paise"]) != step["advance_adjustment_paise"]
            or int(row["resulting_outstanding_paise"]) != outstanding
            or int(row["resulting_advance_paise"]) != advance
        ):
            conn.execute(
                """
                UPDATE transactions
                SET payment_allocated_paise = ?,
                    advance_adjustment_paise = ?,
                    resulting_outstanding_paise = ?,
                    resulting_advance_paise = ?
                WHERE id = ?
                """,
                (
                    step["payment_allocated_paise"],
                    step["advance_adjustment_paise"],
                    outstanding,
                    advance,
                    int(row["id"]),
                ),
            )

    conn.execute(
        """
        UPDATE customers
        SET outstanding_paise = ?, advance_paise = ?
        WHERE id = ?
        """,
        (outstanding, advance, customer_id),
    )
    return outstanding, advance


def init_db(db_path: str | Path = DEFAULT_DB_PATH) -> None:
    """Initialize or safely migrate SQLite tables without losing existing data."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                outstanding_paise INTEGER NOT NULL DEFAULT 0 CHECK (outstanding_paise >= 0),
                advance_paise INTEGER NOT NULL DEFAULT 0 CHECK (advance_paise >= 0),
                created_at TEXT NOT NULL
            );
            """
        )

        # Safely add wallet columns to existing customers table if migrating
        cust_cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(customers)").fetchall()
        }
        migrated_anything = False
        if "outstanding_paise" not in cust_cols:
            conn.execute(
                "ALTER TABLE customers ADD COLUMN outstanding_paise INTEGER NOT NULL DEFAULT 0;"
            )
            migrated_anything = True
        if "advance_paise" not in cust_cols:
            conn.execute(
                "ALTER TABLE customers ADD COLUMN advance_paise INTEGER NOT NULL DEFAULT 0;"
            )
            migrated_anything = True

        tx_master = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'transactions'"
        ).fetchone()

        if tx_master is None:
            conn.execute(_create_transactions_table_sql("transactions"))
        else:
            tx_sql = str(tx_master["sql"] or "")
            tx_cols = {
                r["name"]
                for r in conn.execute("PRAGMA table_info(transactions)").fetchall()
            }
            needs_rebuild = (
                "CREDIT_PURCHASE" not in tx_sql
                or "resulting_outstanding_paise" not in tx_cols
                or "numerator" not in tx_cols
            )
            if needs_rebuild:
                conn.execute("PRAGMA foreign_keys = OFF;")
                try:
                    conn.execute("BEGIN IMMEDIATE;")
                    conn.execute("DROP TABLE IF EXISTS _transactions_legacy;")
                    conn.execute("ALTER TABLE transactions RENAME TO _transactions_legacy;")
                    conn.execute(_create_transactions_table_sql("transactions"))
                    conn.execute(
                        """
                        INSERT INTO transactions (
                            id, customer_id, type, amount_paise, source_transcript,
                            created_at, batch_id
                        )
                        SELECT id, customer_id, type, amount_paise, source_transcript,
                               created_at, batch_id
                        FROM _transactions_legacy;
                        """
                    )
                    conn.execute("DROP TABLE _transactions_legacy;")
                    conn.commit()
                    migrated_anything = True
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    conn.execute("PRAGMA foreign_keys = ON;")

            # Non-destructive column migration preserving all historical transactions
            tx_cols_after = {
                r["name"]
                for r in conn.execute("PRAGMA table_info(transactions)").fetchall()
            }
            if "extracted_customer_name" not in tx_cols_after:
                conn.execute(
                    "ALTER TABLE transactions ADD COLUMN extracted_customer_name TEXT NOT NULL DEFAULT '';"
                )

        # Create customer_aliases table cleanly on new or migrated databases
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS customer_aliases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                alias_name TEXT NOT NULL,
                normalized_alias TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'manual',
                FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_customer_aliases_customer_id
                ON customer_aliases(customer_id);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_customer_aliases_normalized_alias
                ON customer_aliases(normalized_alias);
            CREATE INDEX IF NOT EXISTS idx_transactions_customer_id
                ON transactions(customer_id);
            CREATE INDEX IF NOT EXISTS idx_transactions_batch_id
                ON transactions(batch_id);
            CREATE INDEX IF NOT EXISTS idx_transactions_created_at
                ON transactions(created_at DESC);
            """
        )

        if migrated_anything:
            all_cust_ids = [
                int(r["id"])
                for r in conn.execute("SELECT id FROM customers").fetchall()
            ]
            for cid in all_cust_ids:
                _reconcile_customer_in_conn(conn, cid)
        init_business_tables(conn)
        conn.commit()


def _load_customers_and_aliases_in_conn(
    conn: sqlite3.Connection,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cust_rows = conn.execute(
        "SELECT id, name, outstanding_paise, advance_paise, created_at FROM customers ORDER BY id ASC"
    ).fetchall()
    alias_rows = conn.execute(
        """
        SELECT id, customer_id, alias_name, normalized_alias, created_at, source
        FROM customer_aliases
        ORDER BY id ASC
        """
    ).fetchall()
    return [dict(r) for r in cust_rows], [dict(r) for r in alias_rows]


def _resolve_customer_identity_in_conn(
    conn: sqlite3.Connection, name: str
) -> dict[str, Any]:
    customers, aliases = _load_customers_and_aliases_in_conn(conn)
    return resolve_customer_from_records(name, customers, aliases)


def resolve_customer_identity(
    name: str, db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, Any]:
    """Resolve an extracted or typed customer name against existing customers and aliases."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        return _resolve_customer_identity_in_conn(conn, name)


def _record_alias_in_conn(
    conn: sqlite3.Connection,
    customer_id: int,
    alias_name: str,
    source: str = "manual",
    reassign: bool = False,
) -> dict[str, Any] | None:
    cleaned_alias = normalize_customer_name(alias_name)
    if not cleaned_alias:
        raise ValueError("Alias name cannot be empty.")

    norm_alias = normalize_for_matching(cleaned_alias, strip_honorifics=False)
    if not norm_alias:
        raise ValueError("Alias name cannot be empty.")

    cust_row = conn.execute(
        "SELECT id, name FROM customers WHERE id = ?", (int(customer_id),)
    ).fetchone()
    if cust_row is None:
        raise CustomerNotFoundError(f"Customer id {customer_id} not found.")

    own_norm = normalize_for_matching(str(cust_row["name"]), strip_honorifics=False)
    if norm_alias == own_norm:
        return None

    # Guard against assigning another customer's primary name as an alias without explicit merge
    all_custs = conn.execute("SELECT id, name FROM customers").fetchall()
    for other in all_custs:
        other_id = int(other["id"])
        if other_id != int(customer_id):
            if normalize_for_matching(str(other["name"]), strip_honorifics=False) == norm_alias:
                raise AliasConflictError(
                    f"Alias '{cleaned_alias}' matches existing customer '{other['name']}'. "
                    "Use duplicate customer merge to combine these accounts."
                )

    existing_alias = conn.execute(
        """
        SELECT ca.id, ca.customer_id, ca.alias_name, ca.normalized_alias, ca.created_at, ca.source, c.name AS owner_name
        FROM customer_aliases ca
        INNER JOIN customers c ON c.id = ca.customer_id
        WHERE ca.normalized_alias = ?
        """,
        (norm_alias,),
    ).fetchone()

    now_iso = _utc_now_iso()
    if existing_alias is not None:
        existing_cid = int(existing_alias["customer_id"])
        if existing_cid == int(customer_id):
            return {
                "id": int(existing_alias["id"]),
                "customer_id": existing_cid,
                "alias_name": str(existing_alias["alias_name"]),
                "normalized_alias": str(existing_alias["normalized_alias"]),
                "created_at": str(existing_alias["created_at"]),
                "source": str(existing_alias["source"]),
            }
        if not reassign:
            raise AliasConflictError(
                f"Alias '{cleaned_alias}' is already assigned to customer '{existing_alias['owner_name']}'."
            )
        conn.execute(
            """
            UPDATE customer_aliases
            SET customer_id = ?, alias_name = ?, source = ?
            WHERE id = ?
            """,
            (int(customer_id), cleaned_alias, source, int(existing_alias["id"])),
        )
        return {
            "id": int(existing_alias["id"]),
            "customer_id": int(customer_id),
            "alias_name": cleaned_alias,
            "normalized_alias": norm_alias,
            "created_at": str(existing_alias["created_at"]),
            "source": source,
        }

    cur = conn.execute(
        """
        INSERT INTO customer_aliases (customer_id, alias_name, normalized_alias, created_at, source)
        VALUES (?, ?, ?, ?, ?)
        """,
        (int(customer_id), cleaned_alias, norm_alias, now_iso, source),
    )
    return {
        "id": int(cur.lastrowid),
        "customer_id": int(customer_id),
        "alias_name": cleaned_alias,
        "normalized_alias": norm_alias,
        "created_at": now_iso,
        "source": source,
    }


def list_customer_aliases(
    customer_id: int | None = None,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    """List aliases for one customer or all customers."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        if customer_id is not None:
            rows = conn.execute(
                """
                SELECT id, customer_id, alias_name, normalized_alias, created_at, source
                FROM customer_aliases
                WHERE customer_id = ?
                ORDER BY id ASC
                """,
                (int(customer_id),),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, customer_id, alias_name, normalized_alias, created_at, source
                FROM customer_aliases
                ORDER BY id ASC
                """
            ).fetchall()
        return [dict(r) for r in rows]


def add_customer_alias(
    customer_id: int,
    alias_name: str,
    source: str = "manual",
    reassign: bool = False,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Attach an alternative name / script variant to an existing customer."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE;")
            rec = _record_alias_in_conn(
                conn=conn,
                customer_id=customer_id,
                alias_name=alias_name,
                source=source,
                reassign=reassign,
            )
            conn.commit()
            if rec is None:
                raise ValueError("Alias matches the customer's existing primary name.")
            return rec
        except Exception:
            conn.rollback()
            raise


def delete_customer_alias(
    alias_id: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> bool:
    """Remove an incorrect alias from customer_aliases without affecting transactions."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM customer_aliases WHERE id = ?", (int(alias_id),)
        )
        conn.commit()
        return cur.rowcount > 0


def find_potential_duplicate_customers(
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    """Return suspected duplicate customer groups for manual shopkeeper review."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        customers, aliases = _load_customers_and_aliases_in_conn(conn)
        return find_duplicate_customer_candidates(customers, aliases)


def merge_duplicate_customers(
    source_customer_id: int,
    target_customer_id: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Manually resolve duplicate customer records while preserving accounting integrity.

    - Keeps target_customer_id and its primary display name unchanged.
    - Moves transactions from source_customer_id to target_customer_id WITHOUT altering
      any transaction amounts, types, transcripts, batch IDs, or timestamps.
    - Records source customer's name as a confirmed alias ('merge') on target customer.
    - Recomputes target customer's balances deterministically in Python/SQLite.
    """
    src_id = int(source_customer_id)
    tgt_id = int(target_customer_id)
    if src_id == tgt_id:
        raise ValueError("Source and target customers must be different.")

    init_db(db_path)
    with get_connection(db_path) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE;")
            src = conn.execute(
                "SELECT id, name FROM customers WHERE id = ?", (src_id,)
            ).fetchone()
            tgt = conn.execute(
                "SELECT id, name FROM customers WHERE id = ?", (tgt_id,)
            ).fetchone()
            if src is None:
                raise CustomerNotFoundError(f"Source customer id {src_id} not found.")
            if tgt is None:
                raise CustomerNotFoundError(f"Target customer id {tgt_id} not found.")

            src_name = str(src["name"])
            tgt_name = str(tgt["name"])

            moved_tx = conn.execute(
                "UPDATE transactions SET customer_id = ? WHERE customer_id = ?",
                (tgt_id, src_id),
            ).rowcount

            # Move source customer's existing aliases to target customer cleanly
            src_aliases = conn.execute(
                "SELECT id, alias_name, source FROM customer_aliases WHERE customer_id = ?",
                (src_id,),
            ).fetchall()
            conn.execute("DELETE FROM customer_aliases WHERE customer_id = ?", (src_id,))
            conn.execute("DELETE FROM customers WHERE id = ?", (src_id,))

            _record_alias_in_conn(
                conn=conn,
                customer_id=tgt_id,
                alias_name=src_name,
                source="merge",
                reassign=True,
            )
            for al in src_aliases:
                try:
                    _record_alias_in_conn(
                        conn=conn,
                        customer_id=tgt_id,
                        alias_name=str(al["alias_name"]),
                        source=str(al["source"] or "merge"),
                        reassign=True,
                    )
                except ValueError:
                    pass

            outstanding, advance = _reconcile_customer_in_conn(conn, tgt_id)
            conn.commit()
            return {
                "target_customer_id": tgt_id,
                "target_customer_name": tgt_name,
                "merged_customer_id": src_id,
                "merged_customer_name": src_name,
                "moved_transactions": int(moved_tx),
                "outstanding_paise": outstanding,
                "advance_paise": advance,
            }
        except Exception:
            conn.rollback()
            raise


def create_customer(
    name: str,
    force_create: bool = False,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Create a new customer manually. Raises CustomerAlreadyExistsError if duplicate."""
    cleaned = normalize_customer_name(name)
    if not cleaned:
        raise ValueError("Customer name cannot be empty.")

    init_db(db_path)
    created_at = _utc_now_iso()
    with get_connection(db_path) as conn:
        existing = conn.execute(
            "SELECT id, name, outstanding_paise, advance_paise, created_at FROM customers WHERE name = ? COLLATE NOCASE",
            (cleaned,),
        ).fetchone()
        if existing is not None:
            raise CustomerAlreadyExistsError(
                f"Customer '{existing['name']}' already exists."
            )

        if not force_create:
            resolution = _resolve_customer_identity_in_conn(conn, cleaned)
            if resolution["confidence"] == "HIGH" and resolution["matched_customer"]:
                matched = resolution["matched_customer"]
                raise CustomerAlreadyExistsError(
                    f"Customer '{matched['name']}' already exists (matches '{cleaned}')."
                )

        try:
            cursor = conn.execute(
                """
                INSERT INTO customers (name, outstanding_paise, advance_paise, created_at)
                VALUES (?, 0, 0, ?)
                """,
                (cleaned, created_at),
            )
            conn.commit()
            return {
                "id": cursor.lastrowid,
                "name": cleaned,
                "outstanding_paise": 0,
                "advance_paise": 0,
                "created_at": created_at,
            }
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            raise CustomerAlreadyExistsError(
                f"Customer '{cleaned}' already exists."
            ) from exc


def get_customer_by_id(
    customer_id: int, db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, Any] | None:
    """Fetch a customer row by id."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, name, outstanding_paise, advance_paise, created_at FROM customers WHERE id = ?",
            (int(customer_id),),
        ).fetchone()
        return dict(row) if row else None


def get_customer_by_name(
    name: str, db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, Any] | None:
    """Fetch a customer row by exact name or confirmed HIGH-confidence identity match."""
    cleaned = normalize_customer_name(name)
    if not cleaned:
        return None
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, name, outstanding_paise, advance_paise, created_at FROM customers WHERE name = ? COLLATE NOCASE",
            (cleaned,),
        ).fetchone()
        if row:
            return dict(row)
        resolution = _resolve_customer_identity_in_conn(conn, cleaned)
        if resolution["confidence"] == "HIGH" and resolution["matched_customer"]:
            return dict(resolution["matched_customer"])
        return None


def list_customers(
    search_query: str = "", db_path: str | Path = DEFAULT_DB_PATH
) -> list[dict[str, Any]]:
    """List all customers optionally filtered by primary name or confirmed alias."""
    init_db(db_path)
    query = normalize_customer_name(search_query)
    with get_connection(db_path) as conn:
        if query:
            rows = conn.execute(
                """
                SELECT DISTINCT c.id, c.name, c.outstanding_paise, c.advance_paise, c.created_at
                FROM customers c
                LEFT JOIN customer_aliases ca ON ca.customer_id = c.id
                WHERE c.name LIKE ? COLLATE NOCASE
                   OR ca.alias_name LIKE ? COLLATE NOCASE
                ORDER BY c.name COLLATE NOCASE ASC
                """,
                (f"%{query}%", f"%{query}%"),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, name, outstanding_paise, advance_paise, created_at
                FROM customers
                ORDER BY name COLLATE NOCASE ASC
                """
            ).fetchall()
        return [dict(r) for r in rows]


def get_customer_wallet_in_conn(
    conn: sqlite3.Connection, customer_id: int
) -> tuple[int, int]:
    """Read (outstanding_paise, advance_paise) reconciled from immutable transactions."""
    return _reconcile_customer_in_conn(conn, customer_id)


def get_customer_original_credit_base_paise(
    customer_id: int, db_path: str | Path = DEFAULT_DB_PATH
) -> int:
    """Return original credit base in paise for the current unpaid cycle.

    Starts after the last time outstanding_paise was 0 so earlier settled bills
    do not inflate current fractional payments.
    """
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT type, amount_paise, resulting_outstanding_paise
            FROM transactions
            WHERE customer_id = ?
            ORDER BY id ASC
            """,
            (int(customer_id),),
        ).fetchall()

        cycle_credit = 0
        for r in rows:
            tx_type = str(r["type"])
            amt = int(r["amount_paise"])
            res_out = int(r["resulting_outstanding_paise"])
            if tx_type in CREDIT_TYPES or tx_type == "opening_balance":
                cycle_credit += amt
            if res_out == 0:
                cycle_credit = 0
        return cycle_credit


def get_customer_balance_paise(
    customer_id: int, db_path: str | Path = DEFAULT_DB_PATH
) -> int:
    """Return net balance (outstanding_paise - advance_paise) in paise."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        customer = conn.execute(
            "SELECT id FROM customers WHERE id = ?", (int(customer_id),)
        ).fetchone()
        if customer is None:
            raise CustomerNotFoundError(f"Customer id {customer_id} not found.")
        outstanding, advance = _reconcile_customer_in_conn(conn, int(customer_id))
        conn.commit()
        return outstanding - advance


def get_customer_wallet_paise(
    customer_id: int, db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, int]:
    """Return independent outstanding_paise and advance_paise for a customer."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        customer = conn.execute(
            "SELECT id FROM customers WHERE id = ?", (int(customer_id),)
        ).fetchone()
        if customer is None:
            raise CustomerNotFoundError(f"Customer id {customer_id} not found.")
        outstanding, advance = _reconcile_customer_in_conn(conn, int(customer_id))
        conn.commit()
        return {
            "outstanding_paise": outstanding,
            "advance_paise": advance,
            "net_balance_paise": outstanding - advance,
        }


def get_customer_summary(
    customer_id: int, db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, Any]:
    """Return detailed credit, opening debt, payment, advance, and outstanding totals."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        customer = conn.execute(
            "SELECT id FROM customers WHERE id = ?", (int(customer_id),)
        ).fetchone()
        if customer is None:
            raise CustomerNotFoundError(f"Customer id {customer_id} not found.")
        outstanding, advance = _reconcile_customer_in_conn(conn, int(customer_id))
        conn.commit()

        row = conn.execute(
            """
            SELECT
                c.id,
                c.name,
                c.created_at,
                c.outstanding_paise,
                c.advance_paise,
                COALESCE(SUM(CASE WHEN t.type IN ('credit', 'CREDIT_PURCHASE') THEN t.amount_paise ELSE 0 END), 0) AS credit_paise,
                COALESCE(SUM(CASE WHEN t.type = 'opening_balance' THEN t.amount_paise ELSE 0 END), 0) AS opening_balance_paise,
                COALESCE(SUM(CASE WHEN t.type IN ('payment', 'PAYMENT', 'FRACTIONAL_PAYMENT', 'ADVANCE_DEPOSIT') THEN t.amount_paise ELSE 0 END), 0) AS payment_paise,
                COALESCE(SUM(CASE WHEN t.advance_adjustment_paise < 0 THEN -t.advance_adjustment_paise ELSE 0 END), 0) AS advance_used_paise,
                COUNT(t.id) AS transaction_count
            FROM customers c
            LEFT JOIN transactions t ON t.customer_id = c.id
            WHERE c.id = ?
            GROUP BY c.id, c.name, c.created_at, c.outstanding_paise, c.advance_paise
            """,
            (int(customer_id),),
        ).fetchone()
        data = dict(row)
        data["outstanding_paise"] = outstanding
        data["advance_paise"] = advance
        data["balance_paise"] = outstanding - advance
        alias_rows = conn.execute(
            """
            SELECT id, customer_id, alias_name, normalized_alias, created_at, source
            FROM customer_aliases
            WHERE customer_id = ?
            ORDER BY id ASC
            """,
            (int(customer_id),),
        ).fetchall()
        data["aliases"] = [dict(a) for a in alias_rows]
        return data


def list_customer_summaries(
    search_query: str = "", db_path: str | Path = DEFAULT_DB_PATH
) -> list[dict[str, Any]]:
    """List customers with their independent outstanding, advance, aliases, and total figures."""
    init_db(db_path)
    query = normalize_customer_name(search_query)
    sql = """
        SELECT
            c.id,
            c.name,
            c.created_at,
            c.outstanding_paise,
            c.advance_paise,
            (c.outstanding_paise - c.advance_paise) AS balance_paise,
            COALESCE(SUM(CASE WHEN t.type IN ('credit', 'CREDIT_PURCHASE') THEN t.amount_paise ELSE 0 END), 0) AS credit_paise,
            COALESCE(SUM(CASE WHEN t.type = 'opening_balance' THEN t.amount_paise ELSE 0 END), 0) AS opening_balance_paise,
            COALESCE(SUM(CASE WHEN t.type IN ('payment', 'PAYMENT', 'FRACTIONAL_PAYMENT', 'ADVANCE_DEPOSIT') THEN t.amount_paise ELSE 0 END), 0) AS payment_paise,
            COALESCE(SUM(CASE WHEN t.advance_adjustment_paise < 0 THEN -t.advance_adjustment_paise ELSE 0 END), 0) AS advance_used_paise,
            COUNT(t.id) AS transaction_count
        FROM customers c
        LEFT JOIN transactions t ON t.customer_id = c.id
    """
    params: tuple[Any, ...] = ()
    if query:
        sql += """
            WHERE c.name LIKE ? COLLATE NOCASE
               OR EXISTS (
                   SELECT 1 FROM customer_aliases ca
                   WHERE ca.customer_id = c.id
                     AND ca.alias_name LIKE ? COLLATE NOCASE
               )
        """
        params = (f"%{query}%", f"%{query}%")

    sql += """
        GROUP BY c.id, c.name, c.created_at, c.outstanding_paise, c.advance_paise
        ORDER BY c.outstanding_paise DESC, c.advance_paise DESC, c.name COLLATE NOCASE ASC
    """

    with get_connection(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
        alias_rows = conn.execute(
            """
            SELECT id, customer_id, alias_name, normalized_alias, created_at, source
            FROM customer_aliases
            ORDER BY id ASC
            """
        ).fetchall()
        aliases_by_cid: dict[int, list[dict[str, Any]]] = {}
        for a in alias_rows:
            ad = dict(a)
            aliases_by_cid.setdefault(int(ad["customer_id"]), []).append(ad)
        results = []
        for r in rows:
            item = dict(r)
            item["aliases"] = aliases_by_cid.get(int(item["id"]), [])
            results.append(item)
        return results


def list_transactions(
    customer_id: int | None = None,
    tx_type: str | None = None,
    limit: int | None = None,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    """Fetch auditable transaction history joined with customer names, newest first."""
    init_db(db_path)
    clauses: list[str] = []
    params: list[Any] = []

    if customer_id is not None:
        clauses.append("t.customer_id = ?")
        params.append(int(customer_id))
    if tx_type is not None and tx_type != "all":
        if tx_type not in VALID_TRANSACTION_TYPES:
            raise ValueError(f"Invalid transaction type: {tx_type}")
        if tx_type in ("credit", "CREDIT_PURCHASE"):
            clauses.append("t.type IN ('credit', 'CREDIT_PURCHASE')")
        elif tx_type in ("payment", "PAYMENT"):
            clauses.append("t.type IN ('payment', 'PAYMENT')")
        else:
            clauses.append("t.type = ?")
            params.append(tx_type)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    limit_sql = f"LIMIT {int(limit)}" if limit is not None and int(limit) > 0 else ""

    sql = f"""
        SELECT
            t.id,
            t.customer_id,
            c.name AS customer_name,
            t.extracted_customer_name,
            t.type,
            t.amount_paise,
            t.source_transcript,
            t.description,
            t.amount_type,
            t.numerator,
            t.denominator,
            t.fraction_base,
            t.payment_allocated_paise,
            t.advance_adjustment_paise,
            t.resulting_outstanding_paise,
            t.resulting_advance_paise,
            t.created_at,
            t.batch_id
        FROM transactions t
        INNER JOIN customers c ON c.id = t.customer_id
        {where_sql}
        ORDER BY t.created_at DESC, t.id DESC
        {limit_sql}
    """

    with get_connection(db_path) as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]


def batch_exists(batch_id: str, db_path: str | Path = DEFAULT_DB_PATH) -> bool:
    """Check whether a batch_id has already been committed."""
    if not batch_id:
        return False
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT 1 FROM transactions WHERE batch_id = ? LIMIT 1",
            (batch_id,),
        ).fetchone()
        return row is not None


def check_recent_duplicate(
    customer_name: str,
    tx_type: str,
    amount_paise: int,
    source_transcript: str = "",
    window_seconds: int = 120,
    customer_id: int | None = None,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any] | None:
    """Return a matching recent transaction if an identical one was saved recently."""
    cleaned = normalize_customer_name(customer_name)
    if not cleaned and customer_id is None:
        return None
    init_db(db_path)
    cutoff = (
        datetime.now(timezone.utc) - timedelta(seconds=window_seconds)
    ).strftime("%Y-%m-%d %H:%M:%S")
    with get_connection(db_path) as conn:
        resolved_id = customer_id
        if resolved_id is None and cleaned:
            res = _resolve_customer_identity_in_conn(conn, cleaned)
            if res["confidence"] == "HIGH" and res["matched_customer"]:
                resolved_id = int(res["matched_customer"]["id"])

        if resolved_id is not None:
            row = conn.execute(
                """
                SELECT t.id, c.name AS customer_name, t.type, t.amount_paise, t.created_at, t.source_transcript
                FROM transactions t
                INNER JOIN customers c ON c.id = t.customer_id
                WHERE t.customer_id = ?
                  AND t.type = ?
                  AND t.amount_paise = ?
                  AND t.created_at >= ?
                  AND t.source_transcript = ?
                ORDER BY t.id DESC
                LIMIT 1
                """,
                (int(resolved_id), tx_type, int(amount_paise), cutoff, source_transcript or ""),
            ).fetchone()
            return dict(row) if row else None

        row = conn.execute(
            """
            SELECT t.id, c.name AS customer_name, t.type, t.amount_paise, t.created_at, t.source_transcript
            FROM transactions t
            INNER JOIN customers c ON c.id = t.customer_id
            WHERE c.name = ? COLLATE NOCASE
              AND t.type = ?
              AND t.amount_paise = ?
              AND t.created_at >= ?
              AND t.source_transcript = ?
            ORDER BY t.id DESC
            LIMIT 1
            """,
            (cleaned, tx_type, int(amount_paise), cutoff, source_transcript or ""),
        ).fetchone()
        return dict(row) if row else None


def save_confirmed_transactions(
    items: list[dict[str, Any]],
    batch_id: str,
    allow_duplicate: bool = False,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Atomically save confirmed transactions and update customer outstanding & advance wallets.

    Maintains immutable transaction audit columns and non-negative balances.
    Prevents duplicate batch commits via batch_id.
    """
    if not batch_id or not batch_id.strip():
        raise ValueError("batch_id is required to save transactions.")
    if not items:
        raise ValueError("At least one confirmed transaction is required.")

    init_db(db_path)
    now_iso = _utc_now_iso()
    cutoff_iso = (
        datetime.now(timezone.utc) - timedelta(seconds=120)
    ).strftime("%Y-%m-%d %H:%M:%S")

    with get_connection(db_path) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE;")

            existing_batch = conn.execute(
                "SELECT 1 FROM transactions WHERE batch_id = ? LIMIT 1",
                (batch_id,),
            ).fetchone()
            if existing_batch is not None:
                raise DuplicateBatchError(
                    "These transactions were already saved (duplicate confirmation prevented)."
                )

            saved_records: list[dict[str, Any]] = []
            advance_warnings: list[dict[str, Any]] = []
            created_customers: list[str] = []
            running_wallets: dict[int, tuple[int, int]] = {}

            for idx, item in enumerate(items, start=1):
                customer_name = normalize_customer_name(str(item.get("customer_name", "")))
                extracted_customer_name = normalize_customer_name(
                    str(item.get("extracted_name") or item.get("extracted_customer_name") or customer_name)
                )
                selected_customer_id = item.get("customer_id") or item.get("selected_customer_id")
                identity_decision = str(item.get("identity_decision") or "auto").strip().lower()
                save_alias_flag = bool(item.get("save_alias", True))
                tx_type = str(item.get("type", "")).strip()
                amount_paise = item.get("amount_paise")
                source_transcript = str(item.get("source_transcript", "") or "").strip()
                description = str(item.get("description", "") or "").strip()
                amount_type = str(item.get("amount_type", "EXACT") or "EXACT").strip()
                numerator = item.get("numerator")
                denominator = item.get("denominator")
                fraction_base = item.get("fraction_base")

                if not customer_name and selected_customer_id is None:
                    raise ValueError(f"Row {idx}: Customer name is required.")
                if tx_type not in VALID_TRANSACTION_TYPES:
                    raise ValueError(f"Row {idx}: Invalid transaction type '{tx_type}'.")
                if not isinstance(amount_paise, int) or isinstance(amount_paise, bool) or amount_paise <= 0:
                    raise ValueError(f"Row {idx}: Amount must be a positive integer in paise.")
                if amount_type not in ("EXACT", "FRACTION"):
                    amount_type = "EXACT"

                cust_row = None
                if selected_customer_id is not None:
                    cust_row = conn.execute(
                        "SELECT id, name FROM customers WHERE id = ?",
                        (int(selected_customer_id),),
                    ).fetchone()
                    if cust_row is None:
                        raise CustomerNotFoundError(
                            f"Row {idx}: Selected customer id {selected_customer_id} not found."
                        )
                elif identity_decision == "create_new":
                    cust_row = conn.execute(
                        "SELECT id, name FROM customers WHERE name = ? COLLATE NOCASE",
                        (customer_name,),
                    ).fetchone()
                else:
                    cust_row = conn.execute(
                        "SELECT id, name FROM customers WHERE name = ? COLLATE NOCASE",
                        (customer_name,),
                    ).fetchone()
                    if cust_row is None:
                        res = _resolve_customer_identity_in_conn(conn, customer_name)
                        if res["confidence"] == "HIGH" and res["matched_customer"]:
                            cust_row = conn.execute(
                                "SELECT id, name FROM customers WHERE id = ?",
                                (int(res["matched_customer"]["id"]),),
                            ).fetchone()
                        elif res["confidence"] == "MEDIUM":
                            raise ValueError(
                                f"Row {idx}: {res['reason']}"
                            )

                if cust_row is None:
                    cur = conn.execute(
                        """
                        INSERT INTO customers (name, outstanding_paise, advance_paise, created_at)
                        VALUES (?, 0, 0, ?)
                        """,
                        (customer_name, now_iso),
                    )
                    customer_id = int(cur.lastrowid)
                    canonical_name = customer_name
                    created_customers.append(canonical_name)
                    running_wallets[customer_id] = (0, 0)
                else:
                    customer_id = int(cust_row["id"])
                    canonical_name = str(cust_row["name"])
                    if customer_id not in running_wallets:
                        running_wallets[customer_id] = _reconcile_customer_in_conn(
                            conn, customer_id
                        )
                    # Record confirmed script/honorific alias cleanly if distinct from canonical name
                    if save_alias_flag:
                        for alias_candidate in (extracted_customer_name, customer_name):
                            if alias_candidate:
                                try:
                                    _record_alias_in_conn(
                                        conn=conn,
                                        customer_id=customer_id,
                                        alias_name=alias_candidate,
                                        source=(
                                            "voice_confirmed"
                                            if identity_decision == "use_existing"
                                            else "auto_resolved"
                                        ),
                                        reassign=False,
                                    )
                                except AliasConflictError:
                                    # Never silently overwrite an existing alias belonging to another customer
                                    pass

                if not allow_duplicate:
                    dup = conn.execute(
                        """
                        SELECT id, created_at
                        FROM transactions
                        WHERE customer_id = ?
                          AND type = ?
                          AND amount_paise = ?
                          AND source_transcript = ?
                          AND COALESCE(numerator, 0) = COALESCE(?, 0)
                          AND COALESCE(denominator, 0) = COALESCE(?, 0)
                          AND created_at >= ?
                        LIMIT 1
                        """,
                        (
                            customer_id,
                            tx_type,
                            amount_paise,
                            source_transcript,
                            numerator,
                            denominator,
                            cutoff_iso,
                        ),
                    ).fetchone()
                    if dup is not None:
                        raise DuplicateTransactionError(
                            f"Possible duplicate transaction for '{canonical_name}' "
                            f"({tx_type}, {amount_paise} paise) already saved at {dup['created_at']}."
                        )

                prior_outstanding, prior_advance = running_wallets[customer_id]
                step = _apply_step_to_balances(
                    outstanding=prior_outstanding,
                    advance=prior_advance,
                    tx_type=tx_type,
                    amount_paise=amount_paise,
                )
                new_outstanding = step["outstanding_paise"]
                new_advance = step["advance_paise"]
                running_wallets[customer_id] = (new_outstanding, new_advance)

                if tx_type in PAYMENT_TYPES and amount_paise > prior_outstanding:
                    advance_warnings.append(
                        {
                            "customer_id": customer_id,
                            "customer_name": canonical_name,
                            "prior_balance_paise": prior_outstanding - prior_advance,
                            "prior_outstanding_paise": prior_outstanding,
                            "prior_advance_paise": prior_advance,
                            "payment_paise": amount_paise,
                            "payment_allocated_paise": step["payment_allocated_paise"],
                            "advance_added_paise": step["advance_added_paise"],
                            "new_balance_paise": new_outstanding - new_advance,
                            "new_outstanding_paise": new_outstanding,
                            "new_advance_paise": new_advance,
                            "advance_paise": new_advance,
                        }
                    )

                tx_cur = conn.execute(
                    """
                    INSERT INTO transactions (
                        customer_id, type, amount_paise, extracted_customer_name,
                        source_transcript, description,
                        amount_type, numerator, denominator, fraction_base,
                        payment_allocated_paise, advance_adjustment_paise,
                        resulting_outstanding_paise, resulting_advance_paise,
                        created_at, batch_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        customer_id,
                        tx_type,
                        amount_paise,
                        extracted_customer_name,
                        source_transcript,
                        description,
                        amount_type,
                        numerator,
                        denominator,
                        fraction_base,
                        step["payment_allocated_paise"],
                        step["advance_adjustment_paise"],
                        new_outstanding,
                        new_advance,
                        now_iso,
                        batch_id,
                    ),
                )

                conn.execute(
                    """
                    UPDATE customers
                    SET outstanding_paise = ?, advance_paise = ?
                    WHERE id = ?
                    """,
                    (new_outstanding, new_advance, customer_id),
                )

                # Reflect cash/bank/UPI customer payments automatically in Cashbook (never credit sales)
                if tx_type in PAYMENT_TYPES or tx_type == "ADVANCE_DEPOSIT":
                    cb_method = str(item.get("payment_method") or "cash").strip().lower()
                    if cb_method in ("cash", "bank", "upi", "other"):
                        from cashbook_service import record_cashbook_entry_in_conn

                        record_cashbook_entry_in_conn(
                            conn=conn,
                            entry_type="IN",
                            payment_method=cb_method,
                            amount_paise=amount_paise,
                            description=description or f"Customer payment from {canonical_name}",
                            customer_id=customer_id,
                            reference_type="CUSTOMER_TX",
                            reference_id=f"ctx-{int(tx_cur.lastrowid)}",
                            shop_id=str(item.get("shop_id") or "default"),
                        )

                saved_records.append(
                    {
                        "id": int(tx_cur.lastrowid),
                        "customer_id": customer_id,
                        "customer_name": canonical_name,
                        "extracted_customer_name": extracted_customer_name,
                        "type": tx_type,
                        "amount_paise": amount_paise,
                        "source_transcript": source_transcript,
                        "description": description,
                        "amount_type": amount_type,
                        "numerator": numerator,
                        "denominator": denominator,
                        "fraction_base": fraction_base,
                        "payment_allocated_paise": step["payment_allocated_paise"],
                        "advance_used_paise": step["advance_used_paise"],
                        "advance_added_paise": step["advance_added_paise"],
                        "advance_adjustment_paise": step["advance_adjustment_paise"],
                        "resulting_outstanding_paise": new_outstanding,
                        "resulting_advance_paise": new_advance,
                        "resulting_balance_paise": new_outstanding - new_advance,
                        "created_at": now_iso,
                        "batch_id": batch_id,
                    }
                )

            conn.commit()
            return {
                "saved_count": len(saved_records),
                "saved_transactions": saved_records,
                "created_customers": created_customers,
                "advance_warnings": advance_warnings,
                "batch_id": batch_id,
            }
        except Exception:
            conn.rollback()
            raise


def get_dashboard_metrics(
    recent_limit: int = 10,
    top_customers_limit: int = 5,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Compute dashboard totals, recent transactions, and highest-balance customers."""
    init_db(db_path)
    summaries = list_customer_summaries(db_path=db_path)
    total_outstanding_paise = sum(int(c["outstanding_paise"]) for c in summaries)
    total_advance_paise = sum(int(c["advance_paise"]) for c in summaries)
    net_balance_paise = total_outstanding_paise - total_advance_paise
    total_customers = len(summaries)

    with get_connection(db_path) as conn:
        count_row = conn.execute("SELECT COUNT(*) AS cnt FROM transactions").fetchone()
        total_transactions = int(count_row["cnt"]) if count_row else 0

    top_outstanding = [c for c in summaries if int(c["outstanding_paise"]) > 0][
        :top_customers_limit
    ]
    recent = list_transactions(limit=recent_limit, db_path=db_path)

    return {
        "total_outstanding_paise": total_outstanding_paise,
        "total_advance_paise": total_advance_paise,
        "net_balance_paise": net_balance_paise,
        "total_customers": total_customers,
        "total_transactions": total_transactions,
        "top_outstanding_customers": top_outstanding,
        "recent_transactions": recent,
    }
