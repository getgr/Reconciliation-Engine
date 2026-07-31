"""
reconciliation_engine.py

Automated Reconciliation Engine
--------------------------------
Compares custodian records against accounting (books-and-records) for both
positions and cash, matches by (account, broker, identifier) for positions
and (account, broker, currency) for cash - reflecting real multi-broker /
multi-custodian fund structures where the same security can be held at more
than one broker within the same fund - flags any break beyond configured
tolerance, and writes a consolidated exception report.

Break types:
  QUANTITY_BREAK       - share/unit count disagreement
  PRICE_BREAK          - local price disagreement beyond a % tolerance
  FX_RATE_BREAK        - local-to-base FX rate disagreement beyond a % tolerance
  MARKET_VALUE_BREAK   - base-currency market value disagreement beyond a $ tolerance
  CASH_BREAK           - cash balance (base currency) disagreement beyond a $ tolerance
  MISSING_ON_ACCOUNTING / MISSING_ON_CUSTODIAN - one-sided break

Cost basis is intentionally NOT a break driver: it's a historical/tax concept
rather than a current-market-value driver, so it's carried as an informational
field throughout (visible in the UI) but never flagged as an exception.

This module also exposes build_position_views() / build_cash_views(), which
classify every record into Clean / Has Break / Unmatched and produce both a
side-by-side (custodian vs. accounting columns) and a stacked (one row per
source) representation for use by the UI.

Usage:
    python3 reconciliation_engine.py
    python3 reconciliation_engine.py --qty-tolerance 0 --price-tolerance-pct 0.5 \
        --fx-tolerance-pct 0.1 --mv-tolerance 1000 --cash-tolerance 250
"""

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_DIR.mkdir(exist_ok=True)


@dataclass
class Tolerances:
    qty_tolerance: float = 0            # units; quantity diffs at/under this are ignored
    price_tolerance_pct: float = 1.0    # percent; local price diffs at/under this are ignored
    fx_tolerance_pct: float = 0.1       # percent; FX rate diffs at/under this are ignored
    mv_tolerance: float = 1000.0        # dollars; base-currency market value diffs at/under this are ignored
    cash_tolerance: float = 250.0       # dollars; base-currency cash diffs at/under this are ignored


def load_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def key_positions(row):
    return (row["account"], row["broker"], row["identifier"])


def key_cash(row):
    return (row["account"], row["broker"], row["currency"])


# ---------------------------------------------------------------------------
# Break detection (used for the Exceptions tab / CLI exception report)
# ---------------------------------------------------------------------------

def reconcile_positions(custodian_rows, accounting_rows, tol: Tolerances):
    breaks = []
    custodian_by_key = {key_positions(r): r for r in custodian_rows}
    accounting_by_key = {key_positions(r): r for r in accounting_rows}

    all_keys = set(custodian_by_key) | set(accounting_by_key)

    for key in sorted(all_keys):
        account, broker, identifier = key
        cust = custodian_by_key.get(key)
        acct = accounting_by_key.get(key)

        common = {"account": account, "broker": broker, "identifier": identifier}

        if cust and not acct:
            breaks.append({
                **common, "category": "POSITION", "security_name": cust["security_name"],
                "break_type": "MISSING_ON_ACCOUNTING",
                "custodian_value": cust["quantity"], "accounting_value": "",
                "difference": cust["quantity"],
                "details": f"Custodian holds {cust['quantity']} shares at {broker} not reflected in accounting books.",
            })
            continue
        if acct and not cust:
            breaks.append({
                **common, "category": "POSITION", "security_name": acct["security_name"],
                "break_type": "MISSING_ON_CUSTODIAN",
                "custodian_value": "", "accounting_value": acct["quantity"],
                "difference": acct["quantity"],
                "details": f"Accounting shows {acct['quantity']} shares at {broker} not confirmed by custodian.",
            })
            continue

        # --- both sides present: compare quantity, price, FX rate, market value ---
        # (cost basis is intentionally excluded - informational only, not a break driver)
        name = cust["security_name"]
        cust_qty, acct_qty = to_float(cust["quantity"]), to_float(acct["quantity"])
        cust_price, acct_price = to_float(cust["price"]), to_float(acct["price"])
        cust_fx, acct_fx = to_float(cust["fx_rate"]), to_float(acct["fx_rate"])
        cust_mv_base, acct_mv_base = to_float(cust["market_value_base"]), to_float(acct["market_value_base"])

        qty_diff = cust_qty - acct_qty
        if abs(qty_diff) > tol.qty_tolerance:
            breaks.append({
                **common, "category": "POSITION", "security_name": name, "break_type": "QUANTITY_BREAK",
                "custodian_value": cust_qty, "accounting_value": acct_qty, "difference": round(qty_diff, 2),
                "details": f"Quantity differs by {qty_diff:+.0f} shares.",
            })

        price_diff_pct = abs(cust_price - acct_price) / cust_price * 100 if cust_price else 0
        if price_diff_pct > tol.price_tolerance_pct:
            breaks.append({
                **common, "category": "POSITION", "security_name": name, "break_type": "PRICE_BREAK",
                "custodian_value": cust_price, "accounting_value": acct_price,
                "difference": round(cust_price - acct_price, 4),
                "details": f"Local price differs by {price_diff_pct:.3f}% (custodian {cust_price} vs accounting {acct_price}).",
            })

        fx_diff_pct = abs(cust_fx - acct_fx) / cust_fx * 100 if cust_fx else 0
        if fx_diff_pct > tol.fx_tolerance_pct:
            breaks.append({
                **common, "category": "POSITION", "security_name": name, "break_type": "FX_RATE_BREAK",
                "custodian_value": cust_fx, "accounting_value": acct_fx,
                "difference": round(cust_fx - acct_fx, 5),
                "details": f"FX rate differs by {fx_diff_pct:.3f}% (custodian {cust_fx} vs accounting {acct_fx}).",
            })

        mv_diff = cust_mv_base - acct_mv_base
        if abs(mv_diff) > tol.mv_tolerance:
            breaks.append({
                **common, "category": "POSITION", "security_name": name, "break_type": "MARKET_VALUE_BREAK",
                "custodian_value": cust_mv_base, "accounting_value": acct_mv_base, "difference": round(mv_diff, 2),
                "details": f"Base-currency market value differs by ${mv_diff:,.2f}.",
            })

    return breaks


def reconcile_cash(custodian_rows, accounting_rows, tol: Tolerances):
    breaks = []
    custodian_by_key = {key_cash(r): r for r in custodian_rows}
    accounting_by_key = {key_cash(r): r for r in accounting_rows}

    all_keys = set(custodian_by_key) | set(accounting_by_key)

    for key in sorted(all_keys):
        account, broker, currency = key
        cust = custodian_by_key.get(key)
        acct = accounting_by_key.get(key)
        common = {"account": account, "broker": broker, "identifier": currency}

        if cust and not acct:
            breaks.append({
                **common, "category": "CASH", "security_name": "", "break_type": "MISSING_ON_ACCOUNTING",
                "custodian_value": cust["cash_balance_local"], "accounting_value": "",
                "difference": cust["cash_balance_local"],
                "details": f"Custodian shows {currency} balance at {broker} not reflected in accounting.",
            })
            continue
        if acct and not cust:
            breaks.append({
                **common, "category": "CASH", "security_name": "", "break_type": "MISSING_ON_CUSTODIAN",
                "custodian_value": "", "accounting_value": acct["cash_balance_local"],
                "difference": acct["cash_balance_local"],
                "details": f"Accounting shows {currency} balance at {broker} not confirmed by custodian.",
            })
            continue

        cust_bal_base, acct_bal_base = to_float(cust["cash_balance_base"]), to_float(acct["cash_balance_base"])
        cust_fx, acct_fx = to_float(cust["fx_rate"]), to_float(acct["fx_rate"])

        bal_diff = cust_bal_base - acct_bal_base
        if abs(bal_diff) > tol.cash_tolerance:
            breaks.append({
                **common, "category": "CASH", "security_name": "", "break_type": "CASH_BREAK",
                "custodian_value": cust_bal_base, "accounting_value": acct_bal_base, "difference": round(bal_diff, 2),
                "details": f"{currency} cash (base ccy) differs by ${bal_diff:,.2f}.",
            })

        fx_diff_pct = abs(cust_fx - acct_fx) / cust_fx * 100 if cust_fx else 0
        if fx_diff_pct > tol.fx_tolerance_pct:
            breaks.append({
                **common, "category": "CASH", "security_name": "", "break_type": "FX_RATE_BREAK",
                "custodian_value": cust_fx, "accounting_value": acct_fx, "difference": round(cust_fx - acct_fx, 5),
                "details": f"{currency} FX rate differs by {fx_diff_pct:.3f}%.",
            })

    return breaks


# ---------------------------------------------------------------------------
# View builders (used by the UI: Matched/Unmatched/Holdings tabs)
# ---------------------------------------------------------------------------

def build_position_views(custodian_rows, accounting_rows, tol: Tolerances):
    """Returns (breaks, matched_clean, unmatched, holdings_stacked).

    matched_clean / unmatched: one row per (account, broker, identifier),
        side-by-side custodian_/accounting_ prefixed columns.
    holdings_stacked: one row per actual (account, broker, identifier, source)
        record that exists, tagged with source and match_status.
    """
    breaks = reconcile_positions(custodian_rows, accounting_rows, tol)
    break_map = {}
    for b in breaks:
        k = (b["account"], b["broker"], b["identifier"])
        break_map.setdefault(k, []).append(b["break_type"])

    custodian_by_key = {key_positions(r): r for r in custodian_rows}
    accounting_by_key = {key_positions(r): r for r in accounting_rows}
    all_keys = set(custodian_by_key) | set(accounting_by_key)

    matched_clean, unmatched, holdings = [], [], []

    for key in sorted(all_keys):
        account, broker, identifier = key
        cust = custodian_by_key.get(key)
        acct = accounting_by_key.get(key)
        break_types = break_map.get(key, [])
        one_sided = (cust is None) or (acct is None)
        status = "Unmatched" if one_sided else ("Has Break" if break_types else "Clean")
        ref = cust or acct

        side_by_side = {
            "account": account, "broker": broker, "identifier": identifier,
            "security_name": ref["security_name"], "asset_type": ref["asset_type"],
            "market": ref["market"], "currency": ref["currency"],
            "custodian_quantity": cust["quantity"] if cust else None,
            "accounting_quantity": acct["quantity"] if acct else None,
            "custodian_price": cust["price"] if cust else None,
            "accounting_price": acct["price"] if acct else None,
            "custodian_cost": cust["cost"] if cust else None,
            "accounting_cost": acct["cost"] if acct else None,
            "custodian_fx_rate": cust["fx_rate"] if cust else None,
            "accounting_fx_rate": acct["fx_rate"] if acct else None,
            "custodian_market_value_local": cust["market_value_local"] if cust else None,
            "accounting_market_value_local": acct["market_value_local"] if acct else None,
            "custodian_market_value_base": cust["market_value_base"] if cust else None,
            "accounting_market_value_base": acct["market_value_base"] if acct else None,
        }

        if status == "Clean":
            matched_clean.append(side_by_side)
        else:
            row = dict(side_by_side)
            if break_types:
                row["break_types"] = ", ".join(sorted(set(break_types)))
            else:
                row["break_types"] = "MISSING_ON_ACCOUNTING" if cust else "MISSING_ON_CUSTODIAN"
            unmatched.append(row)

        for source, rec in (("Custodian", cust), ("Accounting", acct)):
            if rec:
                holdings.append({
                    "source": source, "match_status": status,
                    "account": account, "broker": broker, "identifier": identifier,
                    "security_name": rec["security_name"], "asset_type": rec["asset_type"],
                    "market": rec["market"], "currency": rec["currency"],
                    "quantity": rec["quantity"], "price": rec["price"], "cost": rec["cost"],
                    "fx_rate": rec["fx_rate"], "market_value_local": rec["market_value_local"],
                    "market_value_base": rec["market_value_base"],
                })

    return breaks, matched_clean, unmatched, holdings


def build_cash_views(custodian_rows, accounting_rows, tol: Tolerances):
    """Returns (breaks, matched_clean, unmatched, cash_stacked) - same shape as
    build_position_views() but for cash."""
    breaks = reconcile_cash(custodian_rows, accounting_rows, tol)
    break_map = {}
    for b in breaks:
        k = (b["account"], b["broker"], b["identifier"])  # identifier holds currency for cash breaks
        break_map.setdefault(k, []).append(b["break_type"])

    custodian_by_key = {key_cash(r): r for r in custodian_rows}
    accounting_by_key = {key_cash(r): r for r in accounting_rows}
    all_keys = set(custodian_by_key) | set(accounting_by_key)

    matched_clean, unmatched, cash_stacked = [], [], []

    for key in sorted(all_keys):
        account, broker, currency = key
        cust = custodian_by_key.get(key)
        acct = accounting_by_key.get(key)
        break_types = break_map.get((account, broker, currency), [])
        one_sided = (cust is None) or (acct is None)
        status = "Unmatched" if one_sided else ("Has Break" if break_types else "Clean")

        side_by_side = {
            "account": account, "broker": broker, "currency": currency,
            "custodian_cash_balance_local": cust["cash_balance_local"] if cust else None,
            "accounting_cash_balance_local": acct["cash_balance_local"] if acct else None,
            "custodian_fx_rate": cust["fx_rate"] if cust else None,
            "accounting_fx_rate": acct["fx_rate"] if acct else None,
            "custodian_cash_balance_base": cust["cash_balance_base"] if cust else None,
            "accounting_cash_balance_base": acct["cash_balance_base"] if acct else None,
        }

        if status == "Clean":
            matched_clean.append(side_by_side)
        else:
            row = dict(side_by_side)
            if break_types:
                row["break_types"] = ", ".join(sorted(set(break_types)))
            else:
                row["break_types"] = "MISSING_ON_ACCOUNTING" if cust else "MISSING_ON_CUSTODIAN"
            unmatched.append(row)

        for source, rec in (("Custodian", cust), ("Accounting", acct)):
            if rec:
                cash_stacked.append({
                    "source": source, "match_status": status,
                    "account": account, "broker": broker, "currency": currency,
                    "cash_balance_local": rec["cash_balance_local"], "fx_rate": rec["fx_rate"],
                    "cash_balance_base": rec["cash_balance_base"],
                })

    return breaks, matched_clean, unmatched, cash_stacked


# ---------------------------------------------------------------------------
# Reporting / CLI
# ---------------------------------------------------------------------------

def write_exception_report(breaks, path):
    fieldnames = [
        "category", "account", "broker", "identifier", "security_name", "break_type",
        "custodian_value", "accounting_value", "difference", "details",
    ]
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(breaks)


def write_summary(breaks, tol: Tolerances, path):
    by_type = {}
    for b in breaks:
        by_type[b["break_type"]] = by_type.get(b["break_type"], 0) + 1

    by_account = {}
    for b in breaks:
        by_account[b["account"]] = by_account.get(b["account"], 0) + 1

    lines = []
    lines.append("=" * 60)
    lines.append("RECONCILIATION EXCEPTION SUMMARY")
    lines.append("=" * 60)
    lines.append(f"Total breaks flagged: {len(breaks)}")
    lines.append("")
    lines.append("Tolerances applied:")
    lines.append(f"  Quantity tolerance:      {tol.qty_tolerance} units")
    lines.append(f"  Price tolerance:         {tol.price_tolerance_pct}%")
    lines.append(f"  FX rate tolerance:       {tol.fx_tolerance_pct}%")
    lines.append(f"  Market value tolerance:  ${tol.mv_tolerance:,.2f}")
    lines.append(f"  Cash tolerance:          ${tol.cash_tolerance:,.2f}")
    lines.append("")
    lines.append("Breaks by type:")
    for k, v in sorted(by_type.items(), key=lambda x: -x[1]):
        lines.append(f"  {k:<25} {v}")
    lines.append("")
    lines.append("Breaks by account:")
    for k, v in sorted(by_account.items(), key=lambda x: -x[1]):
        lines.append(f"  {k:<20} {v}")
    lines.append("=" * 60)

    text = "\n".join(lines)
    with open(path, "w") as f:
        f.write(text + "\n")
    return text


def main():
    parser = argparse.ArgumentParser(description="Automated Reconciliation Engine")
    parser.add_argument("--qty-tolerance", type=float, default=0)
    parser.add_argument("--price-tolerance-pct", type=float, default=1.0)
    parser.add_argument("--fx-tolerance-pct", type=float, default=0.1)
    parser.add_argument("--mv-tolerance", type=float, default=1000.0)
    parser.add_argument("--cash-tolerance", type=float, default=250.0)
    args = parser.parse_args()

    tol = Tolerances(
        qty_tolerance=args.qty_tolerance,
        price_tolerance_pct=args.price_tolerance_pct,
        fx_tolerance_pct=args.fx_tolerance_pct,
        mv_tolerance=args.mv_tolerance,
        cash_tolerance=args.cash_tolerance,
    )

    custodian_positions = load_csv(DATA_DIR / "custodian_positions.csv")
    accounting_positions = load_csv(DATA_DIR / "accounting_positions.csv")
    custodian_cash = load_csv(DATA_DIR / "custodian_cash.csv")
    accounting_cash = load_csv(DATA_DIR / "accounting_cash.csv")

    position_breaks = reconcile_positions(custodian_positions, accounting_positions, tol)
    cash_breaks = reconcile_cash(custodian_cash, accounting_cash, tol)

    all_breaks = position_breaks + cash_breaks

    write_exception_report(all_breaks, OUTPUT_DIR / "exception_report.csv")
    summary_text = write_summary(all_breaks, tol, OUTPUT_DIR / "summary.txt")

    print(summary_text)
    print(f"\nFull exception report written to: {OUTPUT_DIR / 'exception_report.csv'}")


if __name__ == "__main__":
    main()
