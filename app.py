"""
app.py - Streamlit UI for the Automated Reconciliation Engine

Run with:
    streamlit run app.py

Tabs:
  1. Summary            - breaks by type / account / broker
  2. Exceptions         - all flagged breaks, Excel-style column filters, CSV export
  3. Matched Holdings   - positions on both sides with zero breaks, side-by-side
  4. Unmatched Holdings - positions with any break, or on only one side, side-by-side
  5. Matched Cash       - cash on both sides with zero breaks, side-by-side
  6. Unmatched Cash     - cash with any break, or on only one side, side-by-side
  7. Holdings           - every position, stacked (one row per source), with match_status
  8. Cash               - every cash record, stacked, with match_status

Cost basis is shown as an informational column throughout but is never a break
driver (see reconciliation_engine.py for rationale).
"""

import csv
import io
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent / "src"))
from reconciliation_engine import (  # noqa: E402
    Tolerances, build_position_views, build_cash_views,
)

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"

st.set_page_config(page_title="Reconciliation Engine", page_icon="🔍", layout="wide")

ACCT = "accounting"  # shorthand for the built-in Streamlit accounting number format


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def read_csv_rows(uploaded_file, default_path: Path):
    if uploaded_file is not None:
        text = uploaded_file.getvalue().decode("utf-8")
        return list(csv.DictReader(io.StringIO(text)))
    return list(csv.DictReader(open(default_path)))


def to_df(rows, numeric_cols=()):
    df = pd.DataFrame(rows)
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def num_col(step, label=None):
    return st.column_config.NumberColumn(label=label, format=ACCT, step=step)


def render_filters(df, prefix, fields, search_fields=()):
    """fields: list of (column, label) rendered as multiselects.
    search_fields: list of (column, label) rendered as free-text search boxes.
    Returns the filtered dataframe."""
    if df.empty or (not fields and not search_fields):
        return df

    filtered = df

    if fields:
        cols = st.columns(len(fields))
        for (colname, label), c in zip(fields, cols):
            with c:
                if colname not in df.columns:
                    continue
                options = sorted(df[colname].dropna().unique().tolist())
                selected = st.multiselect(label, options=options, key=f"{prefix}_{colname}_filter")
                if selected:
                    filtered = filtered[filtered[colname].isin(selected)]

    if search_fields:
        scols = st.columns(len(search_fields))
        for (colname, label), c in zip(search_fields, scols):
            with c:
                if colname not in df.columns:
                    continue
                text = st.text_input(label, key=f"{prefix}_{colname}_search")
                if text:
                    filtered = filtered[filtered[colname].str.contains(text, case=False, na=False)]

    return filtered


def download_button(df, prefix, filename):
    st.download_button(
        "⬇ Download CSV (current filter)",
        data=df.to_csv(index=False).encode("utf-8"),
        file_name=filename,
        mime="text/csv",
        key=f"{prefix}_download",
    )


POSITION_NUMERIC_SIDE_BY_SIDE = [
    "custodian_quantity", "accounting_quantity", "custodian_price", "accounting_price",
    "custodian_cost", "accounting_cost", "custodian_fx_rate", "accounting_fx_rate",
    "custodian_market_value_local", "accounting_market_value_local",
    "custodian_market_value_base", "accounting_market_value_base",
]
POSITION_SIDE_BY_SIDE_COLCFG = {
    "custodian_quantity": num_col(1), "accounting_quantity": num_col(1),
    "custodian_price": num_col(0.01), "accounting_price": num_col(0.01),
    "custodian_cost": num_col(0.01), "accounting_cost": num_col(0.01),
    "custodian_fx_rate": num_col(0.00001), "accounting_fx_rate": num_col(0.00001),
    "custodian_market_value_local": num_col(0.01), "accounting_market_value_local": num_col(0.01),
    "custodian_market_value_base": num_col(0.01), "accounting_market_value_base": num_col(0.01),
}

HOLDINGS_STACKED_NUMERIC = ["quantity", "price", "cost", "fx_rate", "market_value_local", "market_value_base"]
HOLDINGS_STACKED_COLCFG = {
    "quantity": num_col(1), "price": num_col(0.01), "cost": num_col(0.01),
    "fx_rate": num_col(0.00001), "market_value_local": num_col(0.01), "market_value_base": num_col(0.01),
}

CASH_NUMERIC_SIDE_BY_SIDE = [
    "custodian_cash_balance_local", "accounting_cash_balance_local",
    "custodian_fx_rate", "accounting_fx_rate",
    "custodian_cash_balance_base", "accounting_cash_balance_base",
]
CASH_SIDE_BY_SIDE_COLCFG = {
    "custodian_cash_balance_local": num_col(0.01), "accounting_cash_balance_local": num_col(0.01),
    "custodian_fx_rate": num_col(0.00001), "accounting_fx_rate": num_col(0.00001),
    "custodian_cash_balance_base": num_col(0.01), "accounting_cash_balance_base": num_col(0.01),
}

CASH_STACKED_NUMERIC = ["cash_balance_local", "fx_rate", "cash_balance_base"]
CASH_STACKED_COLCFG = {
    "cash_balance_local": num_col(0.01), "fx_rate": num_col(0.00001), "cash_balance_base": num_col(0.01),
}

EXCEPTIONS_NUMERIC = ["custodian_value", "accounting_value", "difference"]
EXCEPTIONS_COLCFG = {
    "custodian_value": num_col(0.00001), "accounting_value": num_col(0.00001), "difference": num_col(0.00001),
}


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

st.sidebar.header("⚙️ Tolerances")
qty_tol = st.sidebar.number_input("Quantity tolerance (units)", min_value=0.0, value=0.0, step=1.0)
price_tol = st.sidebar.number_input("Price tolerance (%)", min_value=0.0, value=1.0, step=0.1)
fx_tol = st.sidebar.number_input("FX rate tolerance (%)", min_value=0.0, value=0.1, step=0.05, format="%.2f")
mv_tol = st.sidebar.number_input("Market value tolerance ($)", min_value=0.0, value=1000.0, step=100.0)
cash_tol = st.sidebar.number_input("Cash tolerance ($)", min_value=0.0, value=250.0, step=50.0)
st.sidebar.caption("Cost basis is shown for reference only and is never flagged as a break.")

st.sidebar.divider()
st.sidebar.header("📁 Data")
st.sidebar.caption("Leave blank to use the built-in demo data (16 funds, 12 brokers, 500 securities).")
custodian_pos_file = st.sidebar.file_uploader("Custodian positions CSV", type="csv", key="cp")
accounting_pos_file = st.sidebar.file_uploader("Accounting positions CSV", type="csv", key="ap")
custodian_cash_file = st.sidebar.file_uploader("Custodian cash CSV", type="csv", key="cc")
accounting_cash_file = st.sidebar.file_uploader("Accounting cash CSV", type="csv", key="ac")

run_clicked = st.sidebar.button("▶ Run Reconciliation", type="primary", width='stretch')


# ---------------------------------------------------------------------------
# Run reconciliation
# ---------------------------------------------------------------------------

st.title("🔍 Automated Reconciliation Engine")
st.caption(
    "Custodian vs. accounting position & cash reconciliation — matches by account + broker + "
    "identifier/currency, flags breaks beyond tolerance."
)

if run_clicked or "computed" not in st.session_state:
    tol = Tolerances(
        qty_tolerance=qty_tol, price_tolerance_pct=price_tol, fx_tolerance_pct=fx_tol,
        mv_tolerance=mv_tol, cash_tolerance=cash_tol,
    )

    custodian_positions = read_csv_rows(custodian_pos_file, DATA_DIR / "custodian_positions.csv")
    accounting_positions = read_csv_rows(accounting_pos_file, DATA_DIR / "accounting_positions.csv")
    custodian_cash = read_csv_rows(custodian_cash_file, DATA_DIR / "custodian_cash.csv")
    accounting_cash = read_csv_rows(accounting_cash_file, DATA_DIR / "accounting_cash.csv")

    pos_breaks, pos_matched, pos_unmatched, pos_holdings = build_position_views(
        custodian_positions, accounting_positions, tol
    )
    cash_breaks, cash_matched, cash_unmatched, cash_stacked = build_cash_views(
        custodian_cash, accounting_cash, tol
    )

    all_breaks = pos_breaks + cash_breaks

    st.session_state["computed"] = True
    st.session_state["tol"] = tol
    st.session_state["breaks_df"] = to_df(all_breaks, EXCEPTIONS_NUMERIC)
    st.session_state["pos_matched_df"] = to_df(pos_matched, POSITION_NUMERIC_SIDE_BY_SIDE)
    st.session_state["pos_unmatched_df"] = to_df(pos_unmatched, POSITION_NUMERIC_SIDE_BY_SIDE)
    st.session_state["pos_holdings_df"] = to_df(pos_holdings, HOLDINGS_STACKED_NUMERIC)
    st.session_state["cash_matched_df"] = to_df(cash_matched, CASH_NUMERIC_SIDE_BY_SIDE)
    st.session_state["cash_unmatched_df"] = to_df(cash_unmatched, CASH_NUMERIC_SIDE_BY_SIDE)
    st.session_state["cash_stacked_df"] = to_df(cash_stacked, CASH_STACKED_NUMERIC)
    st.session_state["n_custodian_pos"] = len(custodian_positions)
    st.session_state["n_accounting_pos"] = len(accounting_positions)

breaks_df = st.session_state["breaks_df"]
tol = st.session_state["tol"]
pos_matched_df = st.session_state["pos_matched_df"]
pos_unmatched_df = st.session_state["pos_unmatched_df"]
pos_holdings_df = st.session_state["pos_holdings_df"]
cash_matched_df = st.session_state["cash_matched_df"]
cash_unmatched_df = st.session_state["cash_unmatched_df"]
cash_stacked_df = st.session_state["cash_stacked_df"]


# ---------------------------------------------------------------------------
# Pinned metrics strip (visible on every tab)
# ---------------------------------------------------------------------------

m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Total breaks", len(breaks_df))
m2.metric("Position breaks", int((breaks_df["category"] == "POSITION").sum()) if len(breaks_df) else 0)
m3.metric("Cash breaks", int((breaks_df["category"] == "CASH").sum()) if len(breaks_df) else 0)
m4.metric("Accounts affected", breaks_df["account"].nunique() if len(breaks_df) else 0)
m5.metric("Brokers affected", breaks_df["broker"].nunique() if len(breaks_df) else 0)
st.caption(
    f"Custodian positions loaded: {st.session_state.get('n_custodian_pos', 0):,} · "
    f"Accounting positions loaded: {st.session_state.get('n_accounting_pos', 0):,}"
)
st.divider()


# ---------------------------------------------------------------------------
# Tabs
# ---------------------------------------------------------------------------

tab_summary, tab_exceptions, tab_matched_hold, tab_unmatched_hold, \
    tab_matched_cash, tab_unmatched_cash, tab_holdings, tab_cash = st.tabs([
        "📊 Summary", "⚠️ Exceptions", "✅ Matched Holdings", "❌ Unmatched Holdings",
        "✅ Matched Cash", "❌ Unmatched Cash", "📋 Holdings", "💵 Cash",
    ])

# --- Tab 1: Summary ---
with tab_summary:
    if breaks_df.empty:
        st.success("No breaks found within the current tolerances. 🎉")
    else:
        c1, c2, c3 = st.columns(3)
        with c1:
            st.subheader("Breaks by type")
            by_type = breaks_df["break_type"].value_counts().rename_axis("break_type").reset_index(name="count")
            st.bar_chart(by_type.set_index("break_type"))
        with c2:
            st.subheader("Breaks by account")
            by_account = breaks_df["account"].value_counts().rename_axis("account").reset_index(name="count")
            st.bar_chart(by_account.set_index("account"))
        with c3:
            st.subheader("Breaks by broker")
            by_broker = breaks_df["broker"].value_counts().rename_axis("broker").reset_index(name="count")
            st.bar_chart(by_broker.set_index("broker"))

# --- Tab 2: Exceptions ---
with tab_exceptions:
    st.subheader("All flagged breaks")
    if breaks_df.empty:
        st.success("No breaks found within the current tolerances. 🎉")
    else:
        r1c1, r1c2, r1c3 = st.columns(3)
        with r1c1:
            cat_sel = st.multiselect("Category", sorted(breaks_df["category"].unique()), key="exc_cat")
        with r1c2:
            type_sel = st.multiselect("Break type", sorted(breaks_df["break_type"].unique()), key="exc_type")
        with r1c3:
            acct_sel = st.multiselect("Account", sorted(breaks_df["account"].unique()), key="exc_acct")

        r2c1, r2c2, r2c3 = st.columns(3)
        with r2c1:
            broker_sel = st.multiselect("Broker", sorted(breaks_df["broker"].unique()), key="exc_broker")
        with r2c2:
            sec_sel = st.multiselect(
                "Security", sorted(breaks_df["security_name"].dropna().unique()), key="exc_sec"
            )
        with r2c3:
            search_text = st.text_input("Search details", key="exc_search")

        diff_series = breaks_df["difference"].dropna()
        diff_min = float(diff_series.min()) if len(diff_series) else 0.0
        diff_max = float(diff_series.max()) if len(diff_series) else 0.0
        if diff_min < diff_max:
            diff_range = st.slider(
                "Difference range", min_value=diff_min, max_value=diff_max,
                value=(diff_min, diff_max), key="exc_diff_range",
            )
        else:
            diff_range = (diff_min, diff_max)

        filtered = breaks_df.copy()
        if cat_sel:
            filtered = filtered[filtered["category"].isin(cat_sel)]
        if type_sel:
            filtered = filtered[filtered["break_type"].isin(type_sel)]
        if acct_sel:
            filtered = filtered[filtered["account"].isin(acct_sel)]
        if broker_sel:
            filtered = filtered[filtered["broker"].isin(broker_sel)]
        if sec_sel:
            filtered = filtered[filtered["security_name"].isin(sec_sel)]
        if search_text:
            filtered = filtered[filtered["details"].str.contains(search_text, case=False, na=False)]
        filtered = filtered[
            filtered["difference"].isna()
            | filtered["difference"].between(diff_range[0], diff_range[1])
        ]

        st.dataframe(filtered, width='stretch', hide_index=True, column_config=EXCEPTIONS_COLCFG)
        download_button(filtered, "exceptions", "exception_report.csv")

# --- Tab 3: Matched Holdings ---
with tab_matched_hold:
    st.subheader("Matched holdings — both sides present, zero breaks")
    st.caption(
        "Columns prefixed `custodian_` and `accounting_` show each side's independently "
        "recorded value for the same position. Cost is shown for reference only."
    )
    fields = [("account", "Account"), ("broker", "Broker"), ("currency", "Currency"), ("asset_type", "Asset type")]
    filtered = render_filters(
        pos_matched_df, "matched_hold", fields, search_fields=[("security_name", "Search security name")]
    )
    st.dataframe(filtered, width='stretch', hide_index=True, column_config=POSITION_SIDE_BY_SIDE_COLCFG)
    download_button(filtered, "matched_holdings", "matched_holdings.csv")

# --- Tab 4: Unmatched Holdings ---
with tab_unmatched_hold:
    st.subheader("Unmatched holdings — any break, or on only one side")
    st.caption(
        "Columns prefixed `custodian_` and `accounting_` show each side's independently "
        "recorded value; blank means the position doesn't exist on that side. "
        "`break_types` lists what was flagged."
    )
    fields = [("account", "Account"), ("broker", "Broker"), ("currency", "Currency"), ("asset_type", "Asset type")]
    filtered = render_filters(
        pos_unmatched_df, "unmatched_hold", fields, search_fields=[("security_name", "Search security name")]
    )
    st.dataframe(filtered, width='stretch', hide_index=True, column_config=POSITION_SIDE_BY_SIDE_COLCFG)
    download_button(filtered, "unmatched_holdings", "unmatched_holdings.csv")

# --- Tab 5: Matched Cash ---
with tab_matched_cash:
    st.subheader("Matched cash — both sides present, zero breaks")
    st.caption(
        "Columns prefixed `custodian_` and `accounting_` show each side's independently recorded balance."
    )
    fields = [("account", "Account"), ("broker", "Broker"), ("currency", "Currency")]
    filtered = render_filters(cash_matched_df, "matched_cash", fields)
    st.dataframe(filtered, width='stretch', hide_index=True, column_config=CASH_SIDE_BY_SIDE_COLCFG)
    download_button(filtered, "matched_cash", "matched_cash.csv")

# --- Tab 6: Unmatched Cash ---
with tab_unmatched_cash:
    st.subheader("Unmatched cash — any break, or on only one side")
    st.caption(
        "Columns prefixed `custodian_` and `accounting_` show each side's independently recorded "
        "balance; blank means it doesn't exist on that side. `break_types` lists what was flagged."
    )
    fields = [("account", "Account"), ("broker", "Broker"), ("currency", "Currency")]
    filtered = render_filters(cash_unmatched_df, "unmatched_cash", fields)
    st.dataframe(filtered, width='stretch', hide_index=True, column_config=CASH_SIDE_BY_SIDE_COLCFG)
    download_button(filtered, "unmatched_cash", "unmatched_cash.csv")

# --- Tab 7: Holdings (stacked, all) ---
with tab_holdings:
    st.subheader("All holdings — every position, one row per source")
    st.caption(
        "Every custodian and accounting record, stacked. `source` shows which book the row came "
        "from; `match_status` is Clean / Has Break / Unmatched."
    )
    fields = [
        ("account", "Account"), ("broker", "Broker"), ("currency", "Currency"),
        ("asset_type", "Asset type"), ("source", "Source"), ("match_status", "Match status"),
    ]
    filtered = render_filters(
        pos_holdings_df, "holdings", fields, search_fields=[("security_name", "Search security name")]
    )
    st.dataframe(filtered, width='stretch', hide_index=True, column_config=HOLDINGS_STACKED_COLCFG)
    download_button(filtered, "holdings", "holdings.csv")

# --- Tab 8: Cash (stacked, all) ---
with tab_cash:
    st.subheader("All cash — every record, one row per source")
    st.caption(
        "Every custodian and accounting cash record, stacked. `source` shows which book the row "
        "came from; `match_status` is Clean / Has Break / Unmatched."
    )
    fields = [
        ("account", "Account"), ("broker", "Broker"), ("currency", "Currency"),
        ("source", "Source"), ("match_status", "Match status"),
    ]
    filtered = render_filters(cash_stacked_df, "cash", fields)
    st.dataframe(filtered, width='stretch', hide_index=True, column_config=CASH_STACKED_COLCFG)
    download_button(filtered, "cash", "cash.csv")

st.divider()
st.caption(
    f"Tolerances — Qty: {tol.qty_tolerance} units · Price: {tol.price_tolerance_pct}% · "
    f"FX: {tol.fx_tolerance_pct}% · Market value: ${tol.mv_tolerance:,.2f} · Cash: ${tol.cash_tolerance:,.2f}"
)
