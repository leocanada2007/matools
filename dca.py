from datetime import date
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parent / "data"
DATA_START = date(1990, 1, 1)
DATA_END = date(2026, 11, 30)

INDEX_OPTIONS = {
    "S&P 500": "GSPC",
    "NASDAQ Composite": "IXIC",
}


def load_close(file_stem: str) -> pd.Series:
    path = DATA_DIR / f"{file_stem}.csv"
    df = pd.read_csv(path, parse_dates=["date"], index_col="date")
    close = df["Close"].astype(float).sort_index()
    close = close.loc[(close.index >= pd.Timestamp(DATA_START)) & (close.index <= pd.Timestamp(DATA_END))]
    close.name = "close"
    return close


def simulate(close: pd.Series, start: date, end: date, monthly_amount: float = 100.0):
    start_month = pd.Timestamp(start).to_period("M")
    end_month = pd.Timestamp(end).to_period("M")
    if end_month < start_month:
        raise ValueError("End month must be on or after start month.")

    window_start = start_month.to_timestamp(how="start")
    window_end = end_month.to_timestamp(how="end").normalize()
    prices = close.loc[(close.index >= window_start) & (close.index <= window_end)].copy()
    if prices.empty:
        raise ValueError("No price data in the selected range.")

    months = prices.index.to_period("M")
    contrib_dates = prices.groupby(months, sort=True).head(1).index
    contrib_dates = contrib_dates[
        (contrib_dates.to_period("M") >= start_month) & (contrib_dates.to_period("M") <= end_month)
    ]
    if len(contrib_dates) == 0:
        raise ValueError("No trading days in the selected months.")

    n_months = int(len(contrib_dates))
    lump_amount = monthly_amount * n_months
    first_day = contrib_dates[0]
    prices = prices.loc[first_day:]

    shares_added = pd.Series(0.0, index=prices.index)
    shares_added.loc[contrib_dates] = monthly_amount / prices.loc[contrib_dates]
    dca_shares = shares_added.cumsum()
    ls_shares = lump_amount / float(prices.loc[first_day])

    contributed = pd.Series(0.0, index=prices.index)
    contributed.loc[contrib_dates] = monthly_amount
    contributed = contributed.cumsum()

    nav_dca = dca_shares * prices
    nav_ls = ls_shares * prices
    twr_dca = 100.0 * nav_dca / contributed
    twr_ls = 100.0 * nav_ls / lump_amount
    dd_dca = nav_dca / nav_dca.cummax() - 1.0
    dd_ls = nav_ls / nav_ls.cummax() - 1.0

    result = pd.DataFrame(
        {
            "close": prices,
            "twr_dca": twr_dca,
            "twr_ls": twr_ls,
            "nav_dca": nav_dca,
            "nav_ls": nav_ls,
            "contributed": contributed,
            "dd_dca": dd_dca,
            "dd_ls": dd_ls,
        }
    )

    stats = {
        "n_months": n_months,
        "monthly_amount": monthly_amount,
        "total_contributed": lump_amount,
        "first_day": first_day.date(),
        "last_day": prices.index[-1].date(),
        "start_price": float(prices.iloc[0]),
        "end_price": float(prices.iloc[-1]),
        "dca_end": float(nav_dca.iloc[-1]),
        "ls_end": float(nav_ls.iloc[-1]),
        "twr_dca_end": float(twr_dca.iloc[-1]),
        "twr_ls_end": float(twr_ls.iloc[-1]),
        "max_dd_dca": float(dd_dca.min()),
        "max_dd_ls": float(dd_ls.min()),
    }
    return result, stats


def _money(x: float) -> str:
    return f"${x:,.2f}"


def tab_dca():
    import plotly.express as px
    import streamlit as st

    st.markdown(
        "Compare monthly DCA vs investing the same total amount on day one. "
        "Prices are Yahoo Finance daily closes stored in this repo "
        f"({DATA_START.isoformat()} to {DATA_END.isoformat()}). "
        "Index levels, no dividends. If the 1st is not a trading day, the first trading day of that month is used."
    )

    index_name = st.selectbox("Index", list(INDEX_OPTIONS.keys()))
    monthly_amount = st.number_input("Monthly contribution (USD)", min_value=1.0, value=100.0, step=10.0)

    col_start, col_end = st.columns(2)
    start = col_start.date_input(
        "Start month",
        value=DATA_START,
        min_value=DATA_START,
        max_value=DATA_END,
    )
    end = col_end.date_input(
        "End month",
        value=DATA_END,
        min_value=DATA_START,
        max_value=DATA_END,
    )

    if end.replace(day=1) < start.replace(day=1):
        st.error("End month must be on or after start month.")
        return

    close = load_close(INDEX_OPTIONS[index_name])
    try:
        result, stats = simulate(close, start, end, monthly_amount=monthly_amount)
    except ValueError as exc:
        st.error(str(exc))
        return

    st.caption(
        f"DCA: invest {_money(stats['monthly_amount'])} on the first trading day of each month "
        f"({stats['n_months']} months). "
        f"Lump sum: invest the same total {_money(stats['total_contributed'])} on {stats['first_day']} "
        f"(no market timing). Terminal values use the last trading day of the end month ({stats['last_day']})."
    )

    row1_left, row1_right = st.columns(2)
    row1_left.metric("Total contributed", _money(stats["total_contributed"]))
    row1_right.metric("Months", f"{stats['n_months']}")

    row2_left, row2_right = st.columns(2)
    row2_left.metric("DCA growth (start=100)", f"{stats['twr_dca_end']:.2f}")
    row2_right.metric("Lump-sum growth (start=100)", f"{stats['twr_ls_end']:.2f}")

    row3_left, row3_right = st.columns(2)
    row3_left.metric("DCA terminal value", _money(stats["dca_end"]))
    row3_right.metric("Lump-sum terminal value", _money(stats["ls_end"]))

    row4_left, row4_right = st.columns(2)
    row4_left.metric("Max drawdown (DCA)", f"{100 * stats['max_dd_dca']:.2f}%")
    row4_right.metric("Max drawdown (lump sum)", f"{100 * stats['max_dd_ls']:.2f}%")

    plot_df = result.reset_index().rename(columns={"date": "Date"})

    twr_long = plot_df.melt(
        id_vars=["Date"],
        value_vars=["twr_dca", "twr_ls"],
        var_name="series",
        value_name="growth",
    )
    twr_long["series"] = twr_long["series"].map(
        {
            "twr_dca": "DCA",
            "twr_ls": "Lump sum",
        }
    )
    twr_fig = px.line(
        twr_long,
        x="Date",
        y="growth",
        color="series",
        title="Time-weighted growth (start = 100)",
    )
    twr_fig.update_yaxes(title="Value of each $100 contributed")
    st.plotly_chart(twr_fig, use_container_width=True)
    st.caption(
        "Each line is portfolio value per $100 contributed so far (start = 100). "
        "Lump sum is the index path from day one. DCA uses average cost, so the two lines diverge."
    )

    nav_long = plot_df.melt(
        id_vars=["Date"],
        value_vars=["nav_dca", "nav_ls", "contributed"],
        var_name="series",
        value_name="value",
    )
    nav_long["series"] = nav_long["series"].map(
        {
            "nav_dca": "DCA net value",
            "nav_ls": "Lump-sum net value",
            "contributed": "Cumulative contributions",
        }
    )
    nav_fig = px.line(
        nav_long,
        x="Date",
        y="value",
        color="series",
        title="Net value",
    )
    nav_fig.update_yaxes(title="USD")
    st.plotly_chart(nav_fig, use_container_width=True)

    dd_long = plot_df.melt(
        id_vars=["Date"],
        value_vars=["dd_dca", "dd_ls"],
        var_name="series",
        value_name="drawdown",
    )
    dd_long["series"] = dd_long["series"].map(
        {
            "dd_dca": "DCA",
            "dd_ls": "Lump sum",
        }
    )
    dd_long["drawdown"] = dd_long["drawdown"] * 100.0
    dd_fig = px.line(
        dd_long,
        x="Date",
        y="drawdown",
        color="series",
        title="Drawdown",
    )
    dd_fig.update_yaxes(title="Drawdown (%)")
    st.plotly_chart(dd_fig, use_container_width=True)
