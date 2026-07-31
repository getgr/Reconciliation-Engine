# Automated Reconciliation Engine

A Python tool that automates the daily custodian-vs-accounting reconciliation
process used in fund administration and investment operations: matching
positions and cash by security and broker, flagging breaks beyond a
configurable tolerance, and producing a clean exception report for the
operations team.

This mirrors the break-resolution workflows used at active asset managers,
where custodian records are treated as the source of truth and reconciled
daily against internal accounting books across multiple brokers/sub-custodians
and currencies.

## What it does

1. Loads custodian and accounting position/cash files (CSV)
2. Matches records by **account + broker + identifier** for positions and
   **account + broker + currency** for cash — since the same security can sit
   at more than one broker within the same fund (a common multi-prime-broker
   structure), matching happens at the broker level, not just account level
3. Flags:
   - **Quantity breaks** — share/unit count disagreements
   - **Price breaks** — local-currency pricing discrepancies beyond a % tolerance
   - **FX rate breaks** — local-to-base FX rate disagreements beyond a % tolerance
   - **Market value breaks** — base-currency ($) value differences beyond a tolerance
   - **Cash breaks** — base-currency cash balance differences
   - **One-sided breaks** — a position/cash line exists on only one side
     (`MISSING_ON_ACCOUNTING` / `MISSING_ON_CUSTODIAN`)

   Cost basis is intentionally **not** a break driver — it's a historical/tax
   concept rather than a current-market-value driver, so it's shown as an
   informational column throughout but never flagged as an exception.
4. Writes a consolidated exception report (`output/exception_report.csv`)
   and a plain-text summary (`output/summary.txt`) suitable for a daily
   ops email or log.

## Sample dataset

The bundled demo data reflects a realistic active-manager book:

- **16 funds** (Fund A – Fund P)
- **12 brokers/sub-custodians** (JPM, Citi, GS, MS, RBC, Northern Trust, BNY,
  State Street, TD, UBS, HSBC, Deutsche Bank) — each fund holds assets across
  5–7 of them
- **~500-security universe** spanning US, European (Germany, France,
  Netherlands, Italy, Spain), Japanese, Indian, and Taiwanese holdings, mixing
  real blue-chip names with synthetic filler for volume
- **ISIN identifiers** throughout, with real, checksum-valid ISO 6166 check
  digits — not placeholder strings
- **5 currencies** (USD base, EUR, JPY, INR, TWD), with market value shown in
  both local and base currency via an explicit FX rate column
- **Cost basis, asset type (Equity/ETF/ADR/Fixed Income), and price source**
  (Bloomberg/Markit/Custodian Eval/Local Exchange) columns on every position
- **20,000+ position rows** per side, with breaks seeded across a realistic
  materiality spread — from sub-0.5%-materiality price differences up through
  multi-percent outliers, plus a deliberately small number of FX rate breaks
  (rates rounded to 5 decimals, consistent with how FX is quoted in practice)

## Project structure

```
reconciliation-engine/
├── app.py                         # Streamlit UI (parameters, file upload, charts, table)
├── data/
│   ├── custodian_positions.csv
│   ├── accounting_positions.csv
│   ├── custodian_cash.csv
│   └── accounting_cash.csv
├── src/
│   ├── generate_sample_data.py   # creates the realistic synthetic sample data
│   └── reconciliation_engine.py  # the core matching/tolerance/reporting engine (also the CLI)
├── output/
│   ├── exception_report.csv
│   └── summary.txt
├── requirements.txt
└── README.md
```

## Data schema

**Positions** (`custodian_positions.csv` / `accounting_positions.csv`):

| Column | Description |
|---|---|
| account | Fund (e.g. FUND A) |
| broker | Broker/sub-custodian code |
| identifier | ISIN |
| security_name | |
| asset_type | Equity, ETF, ADR, Fixed Income |
| market | Country of the underlying security |
| currency | Local trading currency |
| quantity | |
| price | Local currency |
| price_source | Bloomberg, Markit, Custodian Eval, or Local Exchange |
| cost | Total cost basis, local currency |
| fx_rate | Local → base (USD), 5 decimals |
| market_value_local | Local currency |
| market_value_base | Converted via fx_rate |

**Cash** (`custodian_cash.csv` / `accounting_cash.csv`):

| Column | Description |
|---|---|
| account | Fund |
| broker | Broker/sub-custodian code |
| currency | |
| cash_balance_local | |
| fx_rate | Local → base (USD), 5 decimals |
| cash_balance_base | |

## Usage — UI (recommended)

The UI is organized into 8 tabs, with a metrics strip pinned above them on
every tab:

| Tab | Shows |
|---|---|
| 📊 Summary | Breaks by type / account / broker (charts) |
| ⚠️ Exceptions | Every flagged break, with Excel-style per-column filters and a numeric range filter on the difference; CSV export |
| ✅ Matched Holdings | Positions on both sides with zero breaks, side-by-side custodian vs. accounting columns |
| ❌ Unmatched Holdings | Positions with any break, or existing on only one side |
| ✅ Matched Cash | Cash on both sides with zero breaks, side-by-side |
| ❌ Unmatched Cash | Cash with any break, or existing on only one side |
| 📋 Holdings | Every position, stacked (one row per source), with `match_status` |
| 💵 Cash | Every cash record, stacked, with `match_status` |

All monetary and quantity figures use accounting-style formatting (thousands
separators, fixed decimals, negative variances shown in parentheses).

```bash
# one-time setup
pip3 install -r requirements.txt

# launch the app
streamlit run app.py
```

This opens automatically in your browser at `http://localhost:8501`. Adjust
tolerances and upload files in the left sidebar, then click **Run
Reconciliation**.

## Usage — command line

For scripting, scheduling, or CI use, the same engine runs headless from the
terminal:

```bash
# (optional) regenerate the synthetic sample data
python3 src/generate_sample_data.py

# run the reconciliation with default tolerances
python3 src/reconciliation_engine.py

# or override tolerances
python3 src/reconciliation_engine.py \
    --qty-tolerance 0 \
    --price-tolerance-pct 0.5 \
    --fx-tolerance-pct 0.1 \
    --mv-tolerance 1000 \
    --cash-tolerance 250
```

The core engine (`src/reconciliation_engine.py`) itself has no dependencies
beyond the Python standard library (`csv`, `argparse`, `dataclasses`) —
`streamlit` and `pandas` are only needed for the UI (`app.py`).

## Sample output

![Reconciliation engine terminal output](docs/terminal_output.png)

The engine also writes a row-level exception report (`output/exception_report.csv`) alongside the summary, e.g.:

| category | account | broker | identifier | security_name | break_type | custodian_value | accounting_value | difference | details |
|---|---|---|---|---|---|---|---|---|---|
| POSITION | FUND A | BNY | ES2X6PKKV857 | Iberdrola SA | FX_RATE_BREAK | 1.08449 | 1.08714 | -0.00265 | FX rate differs by 0.244% |
| POSITION | FUND A | BNY | ESUIPH02Y4E9 | Insurance Holdings NV 016 | PRICE_BREAK | 341.1276 | 373.4461 | -32.3185 | Local price differs by 9.474% |
| POSITION | FUND A | BNY | DEZUQRTYNSU3 | Chemical Industries SpA 069 | MISSING_ON_ACCOUNTING | 250 | | 250 | Custodian holds 250 shares at BNY not reflected in accounting |

## Background

This project was built to reflect real reconciliation and break-resolution
work performed across fund accounting and investment operations roles,
covering NAV reporting, custodian reconciliation, and exception management
for hedge fund and institutional asset management clients.

## Possible extensions

- Swap CSV I/O for a database or API feed
- Add an aging report (breaks open > N days)
- Slack/email delivery of the daily exception summary
- Deploy the UI to Streamlit Community Cloud for a shareable live demo link
