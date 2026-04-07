import streamlit as st
import pandas as pd
import requests
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

# ── Config ────────────────────────────────────────────────────────────────────
API_KEY     = st.secrets["SERP_API_KEY"]
HUBS        = ["TLV", "AMM", "ETM", "SSH"]
HUB_LABELS  = {
    "TLV": "Tel Aviv (TLV)",
    "AMM": "Amman (AMM)",
    "ETM": "Ramon / Eilat (ETM)",
    "SSH": "Sharm el-Sheikh (SSH)",
}
DEST        = "KIX"
START_DATE  = "2026-04-12"
SEARCH_DAYS = 7          # April 12 – 18
MIN_LAY_MIN = 300        # 5 h × 60 min
MAX_RESULTS = 50
SERP_URL    = "https://serpapi.com/search.json"


# ── Helpers ───────────────────────────────────────────────────────────────────
def compute_score(price: float, dur_h: float) -> float:
    """Score = (Price × 0.6) + (Duration_h × 40). Lower is better."""
    return round(price * 0.6 + dur_h * 40, 2)


def _hhmm(airport_dict: dict, key: str) -> str:
    """Extract HH:MM from a SerpApi airport time string like '2026-04-12 14:30'."""
    t = airport_dict.get(key, {}).get("time", "")
    return t[11:16] if len(t) >= 16 else (t or "—")


def _lay_summary(layovers: list) -> str:
    parts = []
    for lay in layovers:
        lh, lm = divmod(lay.get("duration", 0), 60)
        parts.append(f"{lay.get('name', '?')} ({lh}h {lm:02d}m)")
    return " → ".join(parts)


# ── Data fetch (cached 1 h) ───────────────────────────────────────────────────
def _fetch_one(hub: str, date: str) -> list[dict]:
    """Fetch and parse a single hub+date combination. Runs in a thread."""
    try:
        resp = requests.get(
            SERP_URL,
            params={
                "engine":        "google_flights",
                "departure_id":  hub,
                "arrival_id":    DEST,
                "outbound_date": date,
                "currency":      "USD",
                "hl":            "en",
                "type":          "2",   # one-way
                "api_key":       API_KEY,
            },
            timeout=30,
        )
        data = resp.json()
    except Exception:
        return []

    gf_url = data.get("search_metadata", {}).get("google_flights_url", "")
    rows: list[dict] = []

    for bucket in ("best_flights", "other_flights"):
        for opt in data.get(bucket, []):
            layovers = opt.get("layovers", [])

            # ── Critical constraint ────────────────────────────────────────
            if not layovers:                          # direct flight → skip
                continue
            if layovers[0].get("duration", 0) < MIN_LAY_MIN:
                continue                               # first lay < 5 h

            price = opt.get("price")
            if not price:
                continue

            dur_min = opt.get("total_duration", 0)
            dur_h   = round(dur_min / 60, 2)

            segs  = opt.get("flights", [])
            first = segs[0]  if segs else {}
            last  = segs[-1] if segs else {}

            rows.append({
                "Date":        date,
                "Origin":      hub,
                "Hub":         HUB_LABELS.get(hub, hub),
                "Airline":     first.get("airline", "—"),
                "Flight #":    first.get("flight_number", "—"),
                "Dep.":        _hhmm(first, "departure_airport"),
                "Arr.":        _hhmm(last,  "arrival_airport"),
                "Price $":     price,
                "Dur. (h)":    dur_h,
                "1st Lay (h)": round(layovers[0]["duration"] / 60, 2),
                "Layovers":    _lay_summary(layovers),
                "Score":       compute_score(price, dur_h),
                "_url":        gf_url,
            })

    return rows


@st.cache_data(
    show_spinner="Hunting flights — running all searches in parallel…",
    ttl=3600,
)
def fetch_all() -> pd.DataFrame:
    start = datetime.strptime(START_DATE, "%Y-%m-%d")
    dates = [
        (start + timedelta(days=d)).strftime("%Y-%m-%d")
        for d in range(SEARCH_DAYS)
    ]
    combos = [(hub, date) for hub in HUBS for date in dates]   # 28 total

    all_rows: list[dict] = []
    # Fire all 28 requests simultaneously — collapses ~2 min → ~10 s
    with ThreadPoolExecutor(max_workers=len(combos)) as pool:
        futures = {pool.submit(_fetch_one, hub, date): (hub, date)
                   for hub, date in combos}
        for future in as_completed(futures):
            all_rows.extend(future.result())

    df = pd.DataFrame(all_rows) if all_rows else pd.DataFrame()
    if not df.empty:
        df = df.sort_values("Score").head(MAX_RESULTS).reset_index(drop=True)
    return df


# ── Page layout ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Osaka Flight Hunter",
    page_icon="✈️",
    layout="wide",
)

st.title("✈️ Osaka Flight Hunter")
st.caption(
    f"One-way → **KIX** · Departures: **{START_DATE}** to "
    f"**{(datetime.strptime(START_DATE, '%Y-%m-%d') + timedelta(days=SEARCH_DAYS-1)).strftime('%Y-%m-%d')}** · "
    f"Hubs: {', '.join(HUBS)} · "
    f"Constraint: 1st layover ≥ 5 h · "
    f"Score = (Price × 0.6) + (Dur_h × 40) — lower is better"
)

df = fetch_all()

if df.empty:
    st.error(
        "No flights matched the criteria (first layover ≥ 5 h). "
        "The API may have returned no results, or all flights were filtered out. "
        "Check the API key and try again."
    )
    st.stop()

st.success(f"Found **{len(df)}** qualifying flights after filtering and scoring.")

tab_timeline, tab_leaderboard = st.tabs(["📅  Timeline", "🏆  Leaderboard"])


# ── Tab 1 · Timeline ──────────────────────────────────────────────────────────
with tab_timeline:
    available_dates = sorted(df["Date"].unique())

    # Build label like "Sun · Apr 12" for each date
    def _date_label(d: str) -> str:
        dt = datetime.strptime(d, "%Y-%m-%d")
        count = len(df[df["Date"] == d])
        return f"{dt.strftime('%a · %b %d')}  ({count} flights)"

    selected_date = st.radio(
        "Select departure date",
        options=available_dates,
        format_func=_date_label,
        horizontal=True,
    )

    day_df = df[df["Date"] == selected_date].sort_values("Score").reset_index(drop=True)

    st.caption(
        f"Showing **{len(day_df)}** qualifying flights on **{selected_date}** · sorted by score (lower = better)"
    )
    st.divider()

    for rank, (_, row) in enumerate(day_df.iterrows(), start=1):
        with st.container(border=True):
            c1, c2, c3, c4, c5, c6, c7 = st.columns([0.5, 1.8, 1.6, 1.2, 1.2, 1.2, 1])

            c1.metric("Rank", f"#{rank}")
            c2.metric("Hub", row["Hub"])
            c3.metric("Airline", row["Airline"])
            c4.metric("Price", f"${row['Price $']:,}")
            c5.metric("Duration", f"{row['Dur. (h)']} h")
            c6.metric("Score", row["Score"])

            if row["_url"]:
                c7.link_button("Open ↗", row["_url"], use_container_width=True)
            else:
                c7.write("—")

            st.caption(
                f"**Dep.** {row['Dep.']} → **Arr.** {row['Arr.']}  ·  "
                f"**1st layover:** {row['1st Lay (h)']} h  ·  "
                f"**Stops:** {row['Layovers']}"
            )


# ── Tab 2 · Leaderboard ───────────────────────────────────────────────────────
with tab_leaderboard:
    st.subheader(f"Top {len(df)} flights — sorted by Score")
    st.caption("Score = (Price × 0.6) + (Duration_h × 40) · Lower is better · All pass the 5-hour layover constraint.")

    display = df.copy()
    display.index = range(1, len(display) + 1)
    display.index.name = "Rank"

    # Rename for nicer column headers
    display = display.rename(columns={
        "Price $":     "Price (USD)",
        "Dur. (h)":    "Duration (h)",
        "1st Lay (h)": "1st Layover (h)",
        "_url":        "Google Flights",
    })

    st.dataframe(
        display,
        column_config={
            "Google Flights": st.column_config.LinkColumn(
                "Google Flights",
                help="Open this search in Google Flights",
                display_text="Open ↗",
            ),
            "Score": st.column_config.NumberColumn(
                "Score",
                help="(Price × 0.6) + (Duration_h × 40) — lower is better",
                format="%.2f",
            ),
            "Price (USD)": st.column_config.NumberColumn(
                "Price (USD)",
                format="$%d",
            ),
        },
        use_container_width=True,
        height=min(50 + len(display) * 35, 800),
    )

    # Quick stats
    st.divider()
    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Cheapest flight",  f"${df['Price $'].min():,}")
    s2.metric("Best score",        f"{df['Score'].min()}")
    s3.metric("Shortest duration", f"{df['Dur. (h)'].min()} h")
    s4.metric("Hubs with results", df["Origin"].nunique())
