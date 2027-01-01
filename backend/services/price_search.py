
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "udyamai_prices.db"


def search_mandi_prices(
    commodity,
    state=None,
    district=None,
    limit=50
):
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    # First: search the requested district
    exact_results = []

    base_query = """
        SELECT *
        FROM mandi_prices
        WHERE LOWER(commodity) LIKE LOWER(?)
    """

    params = [f"%{commodity}%"]

    if state:
        base_query += " AND LOWER(state) LIKE LOWER(?)"
        params.append(f"%{state}%")

    if district:
        base_query += " AND LOWER(district) LIKE LOWER(?)"
        params.append(f"%{district}%")

    base_query += """
        ORDER BY arrival_date DESC, market
        LIMIT ?
    """
    exact_results = connection.execute(
        base_query, params + [limit]
    ).fetchall()

    # If no district results, search the state
    fallback_used = False

    if not exact_results and district and state:
        fallback_query = """
            SELECT *
            FROM mandi_prices
            WHERE LOWER(commodity) LIKE LOWER(?)
            AND LOWER(state) LIKE LOWER(?)
            ORDER BY arrival_date DESC, market
            LIMIT ?
        """

        exact_results = connection.execute(
            fallback_query,
            [f"%{commodity}%", f"%{state}%", limit]
        ).fetchall()

        fallback_used = True

    # If no state results either, search nationally
    if not exact_results and state:
        national_query = """
            SELECT *
            FROM mandi_prices
            WHERE LOWER(commodity) LIKE LOWER(?)
            ORDER BY arrival_date DESC, market
            LIMIT ?
        """

        exact_results = connection.execute(
            national_query,
            [f"%{commodity}%", limit]
        ).fetchall()

        fallback_used = True

    connection.close()

    results = []

    for row in exact_results:
        item = dict(row)

        # Convert Rs/quintal to Rs/kg
        item["min_price_per_kg"] = round(
            item["min_price"] / 100, 2
        )
        item["max_price_per_kg"] = round(
            item["max_price"] / 100, 2
        )
        item["modal_price_per_kg"] = round(
            item["modal_price"] / 100, 2
        )

        if district:
            if item["district"].strip().lower() == district.strip().lower():
                item["location_match"] = "Exact district match"
            else:
                item["location_match"] = "Other district reference"
        elif state:
            item["location_match"] = "State-level result"
        else:
            item["location_match"] = "National reference"

        item["fallback_used"] = fallback_used

        results.append(item)

    return results


if __name__ == "__main__":

    results = search_mandi_prices(
        commodity="Potato",
        state="Bihar",
        district="Bhagalpur"
    )

    if results:
        for item in results:
            print("\n----------------------------")
            print("Commodity:", item["commodity"])
            print("District:", item["district"])
            print("Market:", item["market"])
            print("Variety:", item["variety"])
            print("Grade:", item["grade"])
            print("Reporting date:", item["arrival_date"])
            print("Minimum price:", item["min_price_per_kg"], "Rs/kg")
            print("Maximum price:", item["max_price_per_kg"], "Rs/kg")
            print("Modal price:", item["modal_price_per_kg"], "Rs/kg")
            print("Location status:", item["location_match"])
            print("Source:", item["source"])

    else:
        print("No matching mandi price records found.")
