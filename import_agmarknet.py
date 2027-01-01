
import sqlite3
import pandas as pd
from pathlib import Path

# Files in the UdyamAI project folder
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

CSV_PATH = DATA_DIR / "price_list.csv"
DB_PATH = DATA_DIR / "udyamai_prices.db"


def import_prices():
    if not CSV_PATH.exists():
        print("ERROR: price_list.csv was not found.")
        return

    df = pd.read_csv(CSV_PATH)

    required_columns = [
        "State",
        "District",
        "Market",
        "Commodity",
        "Variety",
        "Grade",
        "Arrival_Date",
        "Min_x0020_Price",
        "Max_x0020_Price",
        "Modal_x0020_Price"
    ]

    missing = [col for col in required_columns if col not in df.columns]

    if missing:
        print("Missing columns:", missing)
        return

    connection = sqlite3.connect(DB_PATH)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS mandi_prices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            state TEXT NOT NULL,
            district TEXT NOT NULL,
            market TEXT NOT NULL,
            commodity TEXT NOT NULL,
            variety TEXT,
            grade TEXT,
            arrival_date TEXT NOT NULL,
            min_price REAL NOT NULL,
            max_price REAL NOT NULL,
            modal_price REAL NOT NULL,
            unit TEXT NOT NULL DEFAULT 'Rs/quintal',
            source TEXT NOT NULL DEFAULT 'AGMARKNET',
            UNIQUE (
                state, district, market, commodity,
                variety, grade, arrival_date
            )
        )
    """)

    inserted = 0

    for _, row in df.iterrows():
        try:
            date = pd.to_datetime(
                row["Arrival_Date"],
                dayfirst=True,
                errors="raise"
            ).strftime("%Y-%m-%d")

            min_price = float(row["Min_x0020_Price"])
            max_price = float(row["Max_x0020_Price"])
            modal_price = float(row["Modal_x0020_Price"])

            if min_price < 0 or max_price < min_price:
                continue

            if not min_price <= modal_price <= max_price:
                continue

            cursor = connection.execute("""
                INSERT OR IGNORE INTO mandi_prices (
                    state, district, market, commodity,
                    variety, grade, arrival_date,
                    min_price, max_price, modal_price
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                str(row["State"]).strip(),
                str(row["District"]).strip(),
                str(row["Market"]).strip(),
                str(row["Commodity"]).strip(),
                str(row["Variety"]).strip(),
                str(row["Grade"]).strip(),
                date,
                min_price,
                max_price,
                modal_price
            ))

            inserted += cursor.rowcount

        except (ValueError, TypeError):
            continue

    connection.commit()

    total = connection.execute(
        "SELECT COUNT(*) FROM mandi_prices"
    ).fetchone()[0]

    connection.close()

    print("Import completed.")
    print("New records added:", inserted)
    print("Total mandi records in database:", total)


if __name__ == "__main__":
    import_prices()
