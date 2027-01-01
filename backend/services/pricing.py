
import sqlite3
from pathlib import Path
from datetime import datetime

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "udyamai_prices.db"


def get_connection():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_price_database():
    """Create or safely upgrade the local price database."""

    connection = get_connection()

    connection.execute("""
        CREATE TABLE IF NOT EXISTS local_prices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_name TEXT NOT NULL,
            variety TEXT,
            location TEXT NOT NULL,
            market_name TEXT,
            price REAL NOT NULL,
            unit TEXT NOT NULL,
            source_type TEXT NOT NULL,
            source_name TEXT,
            recorded_date TEXT NOT NULL,
            notes TEXT,
            created_at TEXT NOT NULL
        )
    """)

    # Add new fields without deleting existing price records.
    existing_columns = {
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(local_prices)"
        ).fetchall()
    }

    new_columns = {
        "supplier_name": "TEXT",
        "quantity": "REAL",
        "price_type": "TEXT",
        "specification": "TEXT"
    }

    for column, data_type in new_columns.items():
        if column not in existing_columns:
            connection.execute(
                f"ALTER TABLE local_prices ADD COLUMN {column} {data_type}"
            )

    connection.commit()
    connection.close()


def add_price(
    product_name,
    location,
    price,
    unit,
    source_type,
    variety=None,
    market_name=None,
    source_name=None,
    recorded_date=None,
    notes=None,
    supplier_name=None,
    quantity=None,
    price_type=None,
    specification=None
):
    """Save a published, supplier-provided or founder-provided price."""

    if not product_name or not product_name.strip():
        raise ValueError("Product name is required.")

    if not location or not location.strip():
        raise ValueError("Location is required.")

    if price <= 0:
        raise ValueError("Price must be greater than zero.")

    if quantity is not None and quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")

    allowed_sources = [
        "Founder-provided",
        "Supplier-quoted",
        "Published-source",
        "Illustrative-estimate"
    ]

    if source_type not in allowed_sources:
        raise ValueError("Invalid price source type.")

    allowed_price_types = [
        "Wholesale",
        "Retail",
        "Purchase price",
        "Other"
    ]

    if price_type is not None and price_type not in allowed_price_types:
        raise ValueError("Invalid price type.")

    recorded_date = recorded_date or datetime.now().date().isoformat()

    connection = get_connection()

    connection.execute("""
        INSERT INTO local_prices (
            product_name,
            variety,
            location,
            market_name,
            price,
            unit,
            source_type,
            source_name,
            recorded_date,
            notes,
            created_at,
            supplier_name,
            quantity,
            price_type,
            specification
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        product_name.strip(),
        variety,
        location.strip(),
        market_name,
        price,
        unit,
        source_type,
        source_name,
        recorded_date,
        notes,
        datetime.now().isoformat(),
        supplier_name,
        quantity,
        price_type,
        specification
    ))

    connection.commit()
    connection.close()


def get_prices(product_name, location):
    """Retrieve recorded prices for a product and location."""

    connection = get_connection()

    records = connection.execute("""
        SELECT *
        FROM local_prices
        WHERE LOWER(product_name) = LOWER(?)
        AND LOWER(location) = LOWER(?)
        ORDER BY recorded_date DESC, id DESC
    """, (product_name, location)).fetchall()

    connection.close()

    return [dict(record) for record in records]
