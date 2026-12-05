"""Generate a realistic, deliberately messy sales CSV for demos and tests.

Injected problems: missing customer/transaction ids, duplicate transactions, mixed date formats,
unparseable dates, null/negative prices, '$' and ',' in prices, zero/negative quantities and a few
extreme outliers."""
from __future__ import annotations

import argparse
import csv
import random
from datetime import date, timedelta
from pathlib import Path

PRODUCTS = [("P100", "Wireless Mouse", 24.99), ("P101", "Mechanical Keyboard", 89.50),
            ("P102", "USB-C Hub", 39.00), ("P103", "27in Monitor", 249.00),
            ("P104", "Laptop Stand", 34.75), ("P105", "Webcam HD", 59.90),
            ("P106", "Noise Cancelling Headphones", 179.00), ("P107", "Desk Lamp", 22.40)]
COUNTRIES = ["India", "United States", "Germany", "United Kingdom", "Singapore"]


def generate(path: str | Path, rows: int = 2000, seed: int = 42, messy: bool = True) -> Path:
    rng = random.Random(seed)
    today = date.today()
    out: list[list] = []
    for i in range(1, rows + 1):
        pid, pname, base = rng.choice(PRODUCTS)
        d = today - timedelta(days=rng.randint(1, 90))
        price = round(base * rng.uniform(0.9, 1.1), 2)
        out.append([f"T{i:06d}", f"C{rng.randint(1, 600):04d}", pid, pname, rng.randint(1, 5),
                    price, d.isoformat(), rng.choice(COUNTRIES)])
    if messy:
        for row in out:
            r = rng.random()
            d = date.fromisoformat(row[6])
            if r < 0.15:
                row[6] = d.strftime("%d/%m/%Y")
            elif r < 0.25:
                row[6] = d.strftime("%d %b %Y")
            elif r < 0.255:
                row[6] = rng.choice(["32/13/2026", "not available", "00/00/0000"])
            r = rng.random()
            if r < 0.02:
                row[5] = ""
            elif r < 0.023:
                row[5] = -abs(row[5])
            elif r < 0.07:
                row[5] = f"${row[5]:,.2f}"
            elif r < 0.073:
                row[5] = round(row[5] * 60, 2)          # outlier
            if rng.random() < 0.02:
                row[1] = ""
            if rng.random() < 0.002:
                row[0] = ""
            if rng.random() < 0.003:
                row[4] = rng.choice([0, -1])
        for src in rng.sample(out, int(rows * 0.015)):   # duplicate transactions
            out.insert(rng.randint(0, len(out)), list(src))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["transaction_id", "customer_id", "product_id", "product_name", "quantity",
                    "unit_price", "transaction_date", "country"])
        w.writerows(out)
    return path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=2000)
    ap.add_argument("--out", default="data/incoming/sales_sample.csv")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--clean", action="store_true", help="no injected problems")
    a = ap.parse_args()
    print("wrote", generate(a.out, a.rows, a.seed, messy=not a.clean))
