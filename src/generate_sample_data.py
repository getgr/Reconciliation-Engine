"""
generate_sample_data.py

Generates a large, realistic synthetic custodian-vs-accounting dataset for
an active asset manager: 16 funds, multiple brokers/sub-custodians per fund,
a ~500-security universe spanning US, European, Japanese, Indian, and
Taiwanese holdings, with cost basis, FX rates, asset types, and price
sourcing - plus a deliberately varied spread of break materiality across
quantity, price, FX rate, cost basis, and cash.

Run this once (or re-run to regenerate) to (re)create the /data files.
"""

import csv
import random
from pathlib import Path

random.seed(7)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DATA_DIR.mkdir(exist_ok=True)

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

ACCOUNTS = [f"FUND {chr(ord('A') + i)}" for i in range(16)]  # FUND A ... FUND P

BROKERS = [
    "JPM", "CITI", "GS", "MS", "RBC", "NT",
    "BNY", "STATE_STREET", "TD", "UBS", "HSBC", "DB",
]

PRICE_SOURCES = ["Bloomberg", "Markit", "Custodian Eval", "Local Exchange"]

ASSET_TYPE_WEIGHTS = [
    ("Equity", 0.82),
    ("ETF", 0.08),
    ("ADR", 0.05),
    ("Fixed Income", 0.05),
]

# local-currency-to-USD FX rates (base currency = USD), rounded to 5 decimals
BASE_FX_RATES = {
    "USD": 1.00000,
    "EUR": 1.08420,
    "JPY": 0.00665,
    "INR": 0.01204,
    "TWD": 0.03148,
}

REGIONS = {
    "US":  {"country": "United States", "currency": "USD", "target": 250},
    "EU":  {"country": None,            "currency": "EUR", "target": 100},
    "JP":  {"country": "Japan",         "currency": "JPY", "target": 80},
    "IN":  {"country": "India",         "currency": "INR", "target": 40},
    "TW":  {"country": "Taiwan",        "currency": "TWD", "target": 30},
}

EU_COUNTRIES = ["DE", "FR", "NL", "IT", "ES"]
EU_COUNTRY_NAMES = {
    "DE": "Germany", "FR": "France", "NL": "Netherlands", "IT": "Italy", "ES": "Spain",
}

# --- real-name seeds per region (used first; remainder filled synthetically) ---

US_SEEDS = [
    "Apple Inc", "Microsoft Corp", "Amazon.com Inc", "Alphabet Inc", "Meta Platforms Inc",
    "Nvidia Corp", "Tesla Inc", "JPMorgan Chase & Co", "Bank of America Corp", "Wells Fargo & Co",
    "Visa Inc", "Mastercard Inc", "Johnson & Johnson", "Pfizer Inc", "UnitedHealth Group Inc",
    "Procter & Gamble Co", "Coca-Cola Co", "PepsiCo Inc", "Exxon Mobil Corp", "Chevron Corp",
    "Walmart Inc", "Home Depot Inc", "McDonald's Corp", "Nike Inc", "Walt Disney Co",
    "Verizon Communications", "AT&T Inc", "Intel Corp", "Cisco Systems Inc", "IBM Corp",
    "Oracle Corp", "Salesforce Inc", "Adobe Inc", "Netflix Inc", "Costco Wholesale Corp",
    "Boeing Co", "Caterpillar Inc", "3M Co", "Honeywell International", "General Electric Co",
    "Ford Motor Co", "General Motors Co",
]

EU_SEEDS = [
    ("SAP SE", "DE"), ("Siemens AG", "DE"), ("Allianz SE", "DE"), ("Deutsche Bank AG", "DE"),
    ("BASF SE", "DE"), ("Volkswagen AG", "DE"), ("Bayer AG", "DE"),
    ("LVMH Moet Hennessy", "FR"), ("L'Oreal SA", "FR"), ("TotalEnergies SE", "FR"),
    ("Sanofi SA", "FR"), ("Airbus SE", "FR"), ("BNP Paribas SA", "FR"), ("Danone SA", "FR"),
    ("ASML Holding NV", "NL"), ("Unilever NV", "NL"), ("ING Group NV", "NL"), ("Philips NV", "NL"),
    ("Enel SpA", "IT"), ("Eni SpA", "IT"), ("Ferrari NV", "IT"), ("Intesa Sanpaolo SpA", "IT"),
    ("Iberdrola SA", "ES"), ("Banco Santander SA", "ES"), ("Inditex SA", "ES"),
]

JP_SEEDS = [
    "Toyota Motor Corp", "Sony Group Corp", "Honda Motor Co", "Nintendo Co", "SoftBank Group Corp",
    "Mitsubishi UFJ Financial", "Sumitomo Mitsui Financial", "Mizuho Financial Group",
    "Takeda Pharmaceutical", "Keyence Corp", "Fanuc Corp", "Hitachi Ltd", "Panasonic Holdings",
    "Canon Inc", "Fast Retailing Co", "Nissan Motor Co", "Mitsubishi Corp", "Itochu Corp",
    "Nomura Holdings", "Daiichi Sankyo Co",
]

IN_SEEDS = [
    "Reliance Industries", "Tata Consultancy Services", "HDFC Bank", "Infosys Ltd",
    "ICICI Bank", "Hindustan Unilever", "State Bank of India", "Bharti Airtel",
    "ITC Ltd", "Larsen & Toubro", "Kotak Mahindra Bank", "Axis Bank", "Bajaj Finance",
    "Asian Paints", "Maruti Suzuki", "Sun Pharmaceutical", "Wipro Ltd",
    "Mahindra & Mahindra", "Adani Enterprises", "Tata Motors",
]

TW_SEEDS = [
    "Taiwan Semiconductor Mfg", "Hon Hai Precision Industry", "MediaTek Inc",
    "Formosa Plastics Corp", "Chunghwa Telecom", "Cathay Financial Holding",
    "CTBC Financial Holding", "Delta Electronics", "Fubon Financial Holding",
    "Nan Ya Plastics Corp", "United Microelectronics", "Quanta Computer",
    "Yuanta Financial Holding", "Advantech Co", "Uni-President Enterprises",
]

SECTOR_FILLERS = [
    "Industrial Holdings", "Regional Bank Group", "Consumer Products", "Materials Corp",
    "Energy Partners", "Healthcare Systems", "Logistics & Freight", "Utilities Group",
    "Technology Solutions", "Telecom Networks", "Insurance Holdings", "Retail Group",
    "Capital Partners", "Chemical Industries", "Real Estate Trust", "Media & Entertainment",
    "Aerospace Systems", "Food & Beverage", "Semiconductor Devices", "Auto Components",
]

SUFFIX_BY_REGION = {
    "US": ["Inc", "Corp", "Co"],
    "EU": ["SE", "AG", "SA", "NV", "SpA"],
    "JP": ["KK", "Holdings"],
    "IN": ["Ltd"],
    "TW": ["Co Ltd"],
}


# ---------------------------------------------------------------------------
# ISIN generation (with a real, valid ISO 6166 check digit)
# ---------------------------------------------------------------------------

def isin_check_digit(base11: str) -> str:
    converted = "".join(str(int(c, 36)) if c.isalpha() else c for c in base11)
    digits = [int(d) for d in converted]
    total = 0
    parity = len(digits) % 2
    for i, d in enumerate(digits):
        if i % 2 != parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return str((10 - total % 10) % 10)


_used_isins = set()


def generate_isin(country_code: str) -> str:
    while True:
        nsin = "".join(random.choices("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", k=9))
        base = country_code + nsin
        isin = base + isin_check_digit(base)
        if isin not in _used_isins:
            _used_isins.add(isin)
            return isin


# ---------------------------------------------------------------------------
# Build the security universe
# ---------------------------------------------------------------------------

def weighted_asset_type():
    r = random.random()
    cumulative = 0
    for name, weight in ASSET_TYPE_WEIGHTS:
        cumulative += weight
        if r <= cumulative:
            return name
    return ASSET_TYPE_WEIGHTS[-1][0]


def build_universe():
    """Returns a list of security dicts: identifier, security_name, asset_type,
    market, currency, base_price (in local currency)."""
    universe = []

    # --- US ---
    target = REGIONS["US"]["target"]
    names = US_SEEDS[:]
    i = 1
    while len(names) < target:
        names.append(f"{random.choice(SECTOR_FILLERS)} {random.choice(SUFFIX_BY_REGION['US'])} {i:03d}")
        i += 1
    for name in names[:target]:
        universe.append({
            "identifier": generate_isin("US"),
            "security_name": name,
            "asset_type": weighted_asset_type(),
            "market": REGIONS["US"]["country"],
            "currency": "USD",
            "base_price": round(random.uniform(15, 650), 2),
        })

    # --- Europe (mixed countries, all EUR) ---
    target = REGIONS["EU"]["target"]
    seeds = EU_SEEDS[:]
    i = 1
    while len(seeds) < target:
        cc = random.choice(EU_COUNTRIES)
        seeds.append((f"{random.choice(SECTOR_FILLERS)} {random.choice(SUFFIX_BY_REGION['EU'])} {i:03d}", cc))
        i += 1
    for name, cc in seeds[:target]:
        universe.append({
            "identifier": generate_isin(cc),
            "security_name": name,
            "asset_type": weighted_asset_type(),
            "market": EU_COUNTRY_NAMES[cc],
            "currency": "EUR",
            "base_price": round(random.uniform(10, 400), 2),
        })

    # --- Japan ---
    target = REGIONS["JP"]["target"]
    names = JP_SEEDS[:]
    i = 1
    while len(names) < target:
        names.append(f"{random.choice(SECTOR_FILLERS)} {random.choice(SUFFIX_BY_REGION['JP'])} {i:03d}")
        i += 1
    for name in names[:target]:
        universe.append({
            "identifier": generate_isin("JP"),
            "security_name": name,
            "asset_type": weighted_asset_type(),
            "market": REGIONS["JP"]["country"],
            "currency": "JPY",
            "base_price": round(random.uniform(500, 12000), 0),
        })

    # --- India ---
    target = REGIONS["IN"]["target"]
    names = IN_SEEDS[:]
    i = 1
    while len(names) < target:
        names.append(f"{random.choice(SECTOR_FILLERS)} {random.choice(SUFFIX_BY_REGION['IN'])} {i:03d}")
        i += 1
    for name in names[:target]:
        universe.append({
            "identifier": generate_isin("IN"),
            "security_name": name,
            "asset_type": weighted_asset_type(),
            "market": REGIONS["IN"]["country"],
            "currency": "INR",
            "base_price": round(random.uniform(200, 4500), 2),
        })

    # --- Taiwan ---
    target = REGIONS["TW"]["target"]
    names = TW_SEEDS[:]
    i = 1
    while len(names) < target:
        names.append(f"{random.choice(SECTOR_FILLERS)} {random.choice(SUFFIX_BY_REGION['TW'])} {i:03d}")
        i += 1
    for name in names[:target]:
        universe.append({
            "identifier": generate_isin("TW"),
            "security_name": name,
            "asset_type": weighted_asset_type(),
            "market": REGIONS["TW"]["country"],
            "currency": "TWD",
            "base_price": round(random.uniform(20, 1200), 2),
        })

    return universe


# ---------------------------------------------------------------------------
# Break seeding
# ---------------------------------------------------------------------------

# weighted break categories applied per matched row (rest = no break)
BREAK_WEIGHTS = [
    ("NONE", 0.72),
    ("QTY_SMALL", 0.05),
    ("QTY_LARGE", 0.02),
    ("PRICE_SUBMATERIAL", 0.06),
    ("PRICE_TYPICAL", 0.06),
    ("PRICE_OUTLIER", 0.015),
    ("FX_SMALL", 0.01),
    ("FX_LARGE", 0.003),
    ("COST_SMALL", 0.03),
    ("COST_LARGE", 0.01),
    ("MISSING_ON_ACCOUNTING", 0.02),
]


def pick_break_category():
    r = random.random()
    cumulative = 0
    for name, weight in BREAK_WEIGHTS:
        cumulative += weight
        if r <= cumulative:
            return name
    return "NONE"


def jittered_fx(currency):
    """Small natural jitter (< 0.05%) even on 'clean' rows, since custodian and
    accounting rarely pull an FX rate at the exact same millisecond - rounded
    to 5 decimals throughout."""
    base = BASE_FX_RATES[currency]
    if currency == "USD":
        return 1.00000
    return round(base * random.uniform(0.9997, 1.0003), 5)


# ---------------------------------------------------------------------------
# Position generation
# ---------------------------------------------------------------------------

def generate_positions(universe):
    custodian_rows = []
    accounting_rows = []

    account_brokers = {acct: random.sample(BROKERS, k=random.randint(5, 7)) for acct in ACCOUNTS}

    for account in ACCOUNTS:
        for broker in account_brokers[account]:
            holdings = random.sample(universe, k=random.randint(180, 260))

            for sec in holdings:
                currency = sec["currency"]
                quantity = random.choice([250, 500, 1000, 1500, 2000, 2500, 3000, 5000, 7500, 10000])
                price = round(sec["base_price"] * random.uniform(0.95, 1.05), 4)
                cost_price = round(price * random.uniform(0.85, 1.15), 4)
                fx_rate = jittered_fx(currency)

                cust_qty = quantity
                cust_price = price
                cust_cost = round(quantity * cost_price, 2)
                cust_fx = fx_rate
                cust_source = random.choice(PRICE_SOURCES)

                acct_qty = quantity
                acct_price = price
                acct_cost = cust_cost
                acct_fx = fx_rate
                acct_source = random.choice(PRICE_SOURCES)

                category = pick_break_category()

                if category == "QTY_SMALL":
                    acct_qty = max(0, quantity - random.choice([10, 20, 25, 35, 50]))
                elif category == "QTY_LARGE":
                    acct_qty = max(0, quantity - random.choice([500, 750, 1000]))
                elif category == "PRICE_SUBMATERIAL":
                    acct_price = round(price * random.uniform(1.0005, 1.003), 4)
                elif category == "PRICE_TYPICAL":
                    acct_price = round(price * random.uniform(1.01, 1.03), 4)
                elif category == "PRICE_OUTLIER":
                    acct_price = round(price * random.uniform(1.05, 1.10), 4)
                elif category == "FX_SMALL":
                    acct_fx = round(fx_rate * random.uniform(1.001, 1.003), 5) if currency != "USD" else fx_rate
                elif category == "FX_LARGE":
                    acct_fx = round(fx_rate * random.uniform(1.02, 1.03), 5) if currency != "USD" else fx_rate
                elif category == "COST_SMALL":
                    acct_cost = round(cust_cost * random.uniform(0.99, 1.01), 2)
                elif category == "COST_LARGE":
                    acct_cost = round(cust_cost * random.uniform(1.05, 1.15), 2)
                elif category == "MISSING_ON_ACCOUNTING":
                    pass  # handled below - skip adding to accounting_rows

                cust_mv_local = round(cust_qty * cust_price, 2)
                cust_mv_base = round(cust_mv_local * cust_fx, 2)

                custodian_rows.append({
                    "account": account, "broker": broker, "identifier": sec["identifier"],
                    "security_name": sec["security_name"], "asset_type": sec["asset_type"],
                    "market": sec["market"], "currency": currency,
                    "quantity": cust_qty, "price": cust_price, "price_source": cust_source,
                    "cost": cust_cost, "fx_rate": cust_fx,
                    "market_value_local": cust_mv_local, "market_value_base": cust_mv_base,
                })

                if category == "MISSING_ON_ACCOUNTING":
                    continue

                acct_mv_local = round(acct_qty * acct_price, 2)
                acct_mv_base = round(acct_mv_local * acct_fx, 2)

                accounting_rows.append({
                    "account": account, "broker": broker, "identifier": sec["identifier"],
                    "security_name": sec["security_name"], "asset_type": sec["asset_type"],
                    "market": sec["market"], "currency": currency,
                    "quantity": acct_qty, "price": acct_price, "price_source": acct_source,
                    "cost": acct_cost, "fx_rate": acct_fx,
                    "market_value_local": acct_mv_local, "market_value_base": acct_mv_base,
                })

    # a handful of accounting-only rows (settlement timing / MISSING_ON_CUSTODIAN)
    extra_count = max(20, len(custodian_rows) // 200)
    for _ in range(extra_count):
        account = random.choice(ACCOUNTS)
        broker = random.choice(account_brokers[account])
        sec = random.choice(universe)
        currency = sec["currency"]
        quantity = random.choice([250, 500, 1000, 1500])
        price = round(sec["base_price"] * random.uniform(0.95, 1.05), 4)
        fx_rate = jittered_fx(currency)
        mv_local = round(quantity * price, 2)
        accounting_rows.append({
            "account": account, "broker": broker, "identifier": sec["identifier"],
            "security_name": sec["security_name"], "asset_type": sec["asset_type"],
            "market": sec["market"], "currency": currency,
            "quantity": quantity, "price": price, "price_source": random.choice(PRICE_SOURCES),
            "cost": round(quantity * price * random.uniform(0.9, 1.1), 2), "fx_rate": fx_rate,
            "market_value_local": mv_local, "market_value_base": round(mv_local * fx_rate, 2),
        })

    return custodian_rows, accounting_rows, account_brokers


# ---------------------------------------------------------------------------
# Cash generation
# ---------------------------------------------------------------------------

def generate_cash(account_brokers):
    custodian_rows = []
    accounting_rows = []

    currencies = list(BASE_FX_RATES.keys())

    for account in ACCOUNTS:
        for broker in account_brokers[account]:
            n_currencies = random.randint(3, 5)
            chosen = ["USD"] + random.sample([c for c in currencies if c != "USD"], k=n_currencies - 1)

            for currency in chosen:
                base_balance_local = round(random.uniform(50_000, 5_000_000), 2)
                fx_rate = jittered_fx(currency)

                cust_balance = base_balance_local
                cust_fx = fx_rate
                acct_balance = base_balance_local
                acct_fx = fx_rate

                roll = random.random()
                if roll < 0.05:
                    acct_balance = round(base_balance_local - random.uniform(200, 3000), 2)  # small fee/rounding
                elif roll < 0.08:
                    acct_balance = round(base_balance_local - random.uniform(10_000, 75_000), 2)  # unrecorded wire/dividend
                elif roll < 0.09 and currency != "USD":
                    acct_fx = round(fx_rate * random.uniform(1.001, 1.003), 5)  # minimal FX break on cash too

                custodian_rows.append({
                    "account": account, "broker": broker, "currency": currency,
                    "cash_balance_local": cust_balance, "fx_rate": cust_fx,
                    "cash_balance_base": round(cust_balance * cust_fx, 2),
                })
                accounting_rows.append({
                    "account": account, "broker": broker, "currency": currency,
                    "cash_balance_local": acct_balance, "fx_rate": acct_fx,
                    "cash_balance_base": round(acct_balance * acct_fx, 2),
                })

    return custodian_rows, accounting_rows


# ---------------------------------------------------------------------------
# Write / main
# ---------------------------------------------------------------------------

def write_csv(rows, path, fieldnames):
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main():
    universe = build_universe()
    print(f"Security universe: {len(universe)} securities")

    custodian_pos, accounting_pos, account_brokers = generate_positions(universe)
    custodian_cash, accounting_cash = generate_cash(account_brokers)

    pos_fields = [
        "account", "broker", "identifier", "security_name", "asset_type", "market",
        "currency", "quantity", "price", "price_source", "cost", "fx_rate",
        "market_value_local", "market_value_base",
    ]
    cash_fields = ["account", "broker", "currency", "cash_balance_local", "fx_rate", "cash_balance_base"]

    write_csv(custodian_pos, DATA_DIR / "custodian_positions.csv", pos_fields)
    write_csv(accounting_pos, DATA_DIR / "accounting_positions.csv", pos_fields)
    write_csv(custodian_cash, DATA_DIR / "custodian_cash.csv", cash_fields)
    write_csv(accounting_cash, DATA_DIR / "accounting_cash.csv", cash_fields)

    print(f"Custodian positions: {len(custodian_pos)} rows")
    print(f"Accounting positions: {len(accounting_pos)} rows")
    print(f"Custodian cash: {len(custodian_cash)} rows")
    print(f"Accounting cash: {len(accounting_cash)} rows")
    print(f"Total rows: {len(custodian_pos) + len(accounting_pos) + len(custodian_cash) + len(accounting_cash)}")
    print(f"\nFiles written to: {DATA_DIR}")


if __name__ == "__main__":
    main()
