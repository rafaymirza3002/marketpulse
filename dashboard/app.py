"""MarketPulse dashboard. Run: streamlit run dashboard/app.py

Reads the gold layer and views through Athena (workgroup marketpulse, 100 MB scan cap).
Every query filters on the partition column so Athena scans only the needed folders.
"""
from datetime import date, timedelta

import awswrangler as wr
import boto3
import pandas as pd
import streamlit as st

PROFILE, REGION = "marketpulse", "ap-southeast-2"
DB, WG = "marketpulse", "marketpulse"
TICKERS = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA"]

st.set_page_config(page_title="MarketPulse", page_icon="📈", layout="wide")
st.markdown(
    """
    <style>
      .block-container {padding-top: 2rem; max-width: 1200px;}
      h1 {letter-spacing: -0.02em;}
      [data-testid="stMetricValue"] {font-variant-numeric: tabular-nums;}
    </style>
    """,
    unsafe_allow_html=True,
)


# @st.cache_resource
# def session():
#     return boto3.Session(profile_name=PROFILE, region_name=REGION)

@st.cache_resource
def session():
    try:
        aws = dict(st.secrets["aws"])
    except Exception:
        aws = None
    if aws:
        return boto3.Session(
            aws_access_key_id=aws["access_key_id"],
            aws_secret_access_key=aws["secret_access_key"],
            region_name=REGION,
        )
    return boto3.Session(profile_name=PROFILE, region_name=REGION)


@st.cache_data(ttl=600, show_spinner="Querying Athena…")
def q(sql: str) -> pd.DataFrame:
    return wr.athena.read_sql_query(sql, database=DB, workgroup=WG, boto3_session=session(), ctas_approach=False)


def in_list(values):
    return ", ".join(f"'{v}'" for v in values if v in TICKERS)  # whitelist: no SQL injection


st.title("MarketPulse")
st.caption("Does news sentiment move the price? Daily prices and headline sentiment for 7 US stocks.")

with st.sidebar:
    st.header("Filters")
    tickers = st.multiselect("Tickers", TICKERS, default=TICKERS)
    start, end = st.date_input("Trade dates", (date.today() - timedelta(days=30), date.today()))
    st.caption(f"Region {REGION} · workgroup {WG}")

if not tickers:
    st.info("Pick at least one ticker.")
    st.stop()

where = f"trade_date BETWEEN '{start:%Y-%m-%d}' AND '{end:%Y-%m-%d}' AND ticker IN ({in_list(tickers)})"
tab1, tab2, tab3 = st.tabs(["Price vs sentiment", "Headlines", "Does news move price?"])

with tab1:
    df = q(f"SELECT * FROM v_price_vs_sentiment WHERE {where} ORDER BY trade_date")
    if df.empty:
        st.info("No gold rows in this range yet. The nightly pipeline builds them at 01:00 UTC.")
    else:
        latest = df.sort_values("trade_date").groupby("ticker").tail(1).set_index("ticker")
        items = list(latest.iterrows())
        for i in range(0, len(items), 4):  # rows of 4 so prices never truncate
            for c, (t, r) in zip(st.columns(4), items[i:i + 4]):
                c.metric(t, f"${r['close']:.2f}", f"{r['pct_change']:+.2f}%" if pd.notna(r["pct_change"]) else None)
        if df.trade_date.nunique() < 2:
            st.caption("Only one trading day collected so far; the lines fill in as nightly runs add days.")
        st.subheader("Close price")
        st.line_chart(df.pivot_table(index="trade_date", columns="ticker", values="close"))
        st.subheader("Average headline sentiment (−1 … +1)")
        st.bar_chart(df.pivot_table(index="trade_date", columns="ticker", values="avg_score"))
        st.dataframe(df, hide_index=True, use_container_width=True)

with tab2:
    neg = q(
        "SELECT published_date, ticker, score, method, headline, url FROM v_most_negative "
        f"WHERE published_date BETWEEN '{start:%Y-%m-%d}' AND '{end:%Y-%m-%d}' "
        f"AND ticker IN ({in_list(tickers)}) ORDER BY score, published_date DESC LIMIT 200"
    )
    st.subheader("Most negative headlines (score ≤ −0.5)")
    if neg.empty:
        st.info("No strongly negative headlines in this range.")
    else:
        st.dataframe(neg, hide_index=True, use_container_width=True,
                     column_config={"url": st.column_config.LinkColumn("link", display_text="open")})

with tab3:
    corr = q(f"SELECT * FROM v_sentiment_next_day WHERE ticker IN ({in_list(tickers)}) ORDER BY ticker")
    st.subheader("Correlation: today's sentiment vs tomorrow's % change")
    st.dataframe(corr, hide_index=True, use_container_width=True)
    st.caption(
        "Correlation is not causation, and a few weeks of daily data is a very small sample. "
        "Treat this as an engineering demo, not a trading signal."
    )
