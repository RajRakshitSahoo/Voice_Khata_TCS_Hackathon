"""Business expansion SQLite schema & safe migrations for Voice Khata.

Creates and migrates tables for:
- products & inventory_movements
- suppliers & supplier_transactions
- invoices & invoice_items
- cashbook_entries
- reminder_history

Preserves all existing customer, alias, and transaction records.
"""

from __future__ import annotations

import sqlite3


def init_business_tables(conn: sqlite3.Connection) -> None:
    """Create or safely migrate all business expansion tables and indexes."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id TEXT NOT NULL DEFAULT 'default',
            name TEXT NOT NULL,
            sku TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'General',
            unit TEXT NOT NULL DEFAULT 'piece',
            purchase_price_paise INTEGER NOT NULL DEFAULT 0 CHECK (purchase_price_paise >= 0),
            selling_price_paise INTEGER NOT NULL DEFAULT 0 CHECK (selling_price_paise >= 0),
            stock_milli INTEGER NOT NULL DEFAULT 0,
            low_stock_threshold_milli INTEGER NOT NULL DEFAULT 5000,
            gst_rate_bps INTEGER NOT NULL DEFAULT 0 CHECK (gst_rate_bps IN (0, 500, 1200, 1800, 2800)),
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(shop_id, sku)
        );
        CREATE INDEX IF NOT EXISTS idx_products_shop_name
            ON products(shop_id, name COLLATE NOCASE);
        CREATE INDEX IF NOT EXISTS idx_products_shop_category
            ON products(shop_id, category);

        CREATE TABLE IF NOT EXISTS inventory_movements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id TEXT NOT NULL DEFAULT 'default',
            product_id INTEGER NOT NULL,
            movement_type TEXT NOT NULL CHECK (
                movement_type IN ('STOCK_IN', 'STOCK_OUT', 'ADJUSTMENT', 'SALE_INVOICE', 'PURCHASE_INVOICE')
            ),
            delta_milli INTEGER NOT NULL,
            resulting_stock_milli INTEGER NOT NULL,
            unit_cost_paise INTEGER NOT NULL DEFAULT 0,
            reference_type TEXT NOT NULL DEFAULT '',
            reference_id TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE RESTRICT
        );
        CREATE INDEX IF NOT EXISTS idx_inv_movements_shop_prod
            ON inventory_movements(shop_id, product_id, id DESC);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_inv_movements_ref_unique
            ON inventory_movements(shop_id, product_id, reference_type, reference_id)
            WHERE reference_type != '' AND reference_id != '';

        CREATE TABLE IF NOT EXISTS suppliers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id TEXT NOT NULL DEFAULT 'default',
            name TEXT NOT NULL,
            phone TEXT NOT NULL DEFAULT '',
            address TEXT NOT NULL DEFAULT '',
            opening_payable_paise INTEGER NOT NULL DEFAULT 0 CHECK (opening_payable_paise >= 0),
            payable_paise INTEGER NOT NULL DEFAULT 0 CHECK (payable_paise >= 0),
            advance_paid_paise INTEGER NOT NULL DEFAULT 0 CHECK (advance_paid_paise >= 0),
            preferred_language TEXT NOT NULL DEFAULT 'Hindi',
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE(shop_id, name COLLATE NOCASE)
        );
        CREATE INDEX IF NOT EXISTS idx_suppliers_shop_name
            ON suppliers(shop_id, name COLLATE NOCASE);

        CREATE TABLE IF NOT EXISTS supplier_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id TEXT NOT NULL DEFAULT 'default',
            supplier_id INTEGER NOT NULL,
            type TEXT NOT NULL CHECK (type IN ('PURCHASE', 'PAYMENT', 'OPENING_BALANCE')),
            amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
            payment_method TEXT NOT NULL DEFAULT 'credit',
            reference_id TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            resulting_payable_paise INTEGER NOT NULL DEFAULT 0,
            resulting_advance_paise INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            batch_id TEXT NOT NULL,
            FOREIGN KEY (supplier_id) REFERENCES suppliers(id) ON DELETE RESTRICT
        );
        CREATE INDEX IF NOT EXISTS idx_supplier_tx_shop_supp
            ON supplier_transactions(shop_id, supplier_id, id DESC);
        CREATE INDEX IF NOT EXISTS idx_supplier_tx_batch
            ON supplier_transactions(shop_id, batch_id);

        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id TEXT NOT NULL DEFAULT 'default',
            invoice_number TEXT NOT NULL,
            invoice_type TEXT NOT NULL CHECK (invoice_type IN ('SALE', 'PURCHASE', 'EXPENSE')),
            invoice_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'CONFIRMED', 'CANCELLED')),
            customer_id INTEGER,
            supplier_id INTEGER,
            party_name TEXT NOT NULL DEFAULT '',
            party_phone TEXT NOT NULL DEFAULT '',
            is_gst_invoice INTEGER NOT NULL DEFAULT 0,
            supply_type TEXT NOT NULL DEFAULT 'INTRA_STATE' CHECK (supply_type IN ('INTRA_STATE', 'INTER_STATE')),
            pricing_mode TEXT NOT NULL DEFAULT 'EXCLUSIVE' CHECK (pricing_mode IN ('EXCLUSIVE', 'INCLUSIVE')),
            subtotal_paise INTEGER NOT NULL DEFAULT 0,
            discount_paise INTEGER NOT NULL DEFAULT 0,
            taxable_paise INTEGER NOT NULL DEFAULT 0,
            cgst_paise INTEGER NOT NULL DEFAULT 0,
            sgst_paise INTEGER NOT NULL DEFAULT 0,
            igst_paise INTEGER NOT NULL DEFAULT 0,
            gst_total_paise INTEGER NOT NULL DEFAULT 0,
            grand_total_paise INTEGER NOT NULL DEFAULT 0,
            paid_paise INTEGER NOT NULL DEFAULT 0,
            payment_status TEXT NOT NULL DEFAULT 'UNPAID' CHECK (payment_status IN ('PAID', 'PARTIAL', 'UNPAID')),
            payment_method TEXT NOT NULL DEFAULT 'cash' CHECK (payment_method IN ('cash', 'upi', 'bank', 'credit', 'other')),
            notes TEXT NOT NULL DEFAULT '',
            posted_batch_id TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(shop_id, invoice_number),
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE SET NULL,
            FOREIGN KEY (supplier_id) REFERENCES suppliers(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_invoices_shop_date
            ON invoices(shop_id, invoice_date DESC, id DESC);

        CREATE TABLE IF NOT EXISTS invoice_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_id INTEGER NOT NULL,
            product_id INTEGER,
            item_name TEXT NOT NULL,
            unit TEXT NOT NULL DEFAULT 'piece',
            quantity_milli INTEGER NOT NULL CHECK (quantity_milli > 0),
            unit_price_paise INTEGER NOT NULL CHECK (unit_price_paise >= 0),
            cost_price_paise INTEGER NOT NULL DEFAULT 0,
            discount_paise INTEGER NOT NULL DEFAULT 0,
            gst_rate_bps INTEGER NOT NULL DEFAULT 0,
            taxable_paise INTEGER NOT NULL DEFAULT 0,
            cgst_paise INTEGER NOT NULL DEFAULT 0,
            sgst_paise INTEGER NOT NULL DEFAULT 0,
            igst_paise INTEGER NOT NULL DEFAULT 0,
            gst_amount_paise INTEGER NOT NULL DEFAULT 0,
            line_total_paise INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (invoice_id) REFERENCES invoices(id) ON DELETE CASCADE,
            FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_invoice_items_invoice
            ON invoice_items(invoice_id);

        CREATE TABLE IF NOT EXISTS cashbook_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id TEXT NOT NULL DEFAULT 'default',
            entry_date TEXT NOT NULL,
            entry_type TEXT NOT NULL CHECK (entry_type IN ('IN', 'OUT')),
            payment_method TEXT NOT NULL CHECK (payment_method IN ('cash', 'bank', 'upi', 'other')),
            amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
            description TEXT NOT NULL DEFAULT '',
            customer_id INTEGER,
            supplier_id INTEGER,
            invoice_id INTEGER,
            reference_type TEXT NOT NULL DEFAULT '',
            reference_id TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE SET NULL,
            FOREIGN KEY (supplier_id) REFERENCES suppliers(id) ON DELETE SET NULL,
            FOREIGN KEY (invoice_id) REFERENCES invoices(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_cashbook_shop_date
            ON cashbook_entries(shop_id, entry_date DESC, id DESC);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_cashbook_ref_unique
            ON cashbook_entries(shop_id, reference_type, reference_id)
            WHERE reference_type != '' AND reference_id != '';

        CREATE TABLE IF NOT EXISTS reminder_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id TEXT NOT NULL DEFAULT 'default',
            customer_id INTEGER NOT NULL,
            language TEXT NOT NULL,
            message_text TEXT NOT NULL,
            outstanding_paise INTEGER NOT NULL DEFAULT 0,
            advance_paise INTEGER NOT NULL DEFAULT 0,
            due_date TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'PREPARED' CHECK (status IN ('PREPARED', 'MARKED_REMINDED', 'SNOOZED')),
            snoozed_until TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_reminder_history_shop_cust
            ON reminder_history(shop_id, customer_id, id DESC);
        """
    )
