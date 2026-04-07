# Osaka Flight Hunter — Business Rules

## 1. Search Parameters

| Parameter        | Value                                |
|------------------|--------------------------------------|
| Destination      | KIX (Kansai International Airport)   |
| Trip type        | One-way                              |
| Start Date       | April 12, 2026                       |
| Search Window    | 7 days (April 12 – April 18, 2026)   |
| Currency         | USD                                  |
| Max results      | 50 (after filtering and ranking)     |

## 2. Departure Hubs

| Code | Airport                                |
|------|----------------------------------------|
| TLV  | Ben Gurion International (Tel Aviv)    |
| AMM  | Queen Alia International (Amman)       |
| ETH  | Ramon Airport (Eilat)                  |
| SSH  | Sharm el-Sheikh International          |

## 3. Critical Constraint — Minimum First Layover

> **The first layover duration MUST be ≥ 5 hours (300 minutes).**

- Any flight result where the first connecting stop is shorter than 5 hours is **disqualified** and excluded from all views.
- Direct flights (zero layovers) are also **excluded** because the constraint cannot be met.
- This rule is applied before scoring. It is non-negotiable.

**Rationale:** The student group requires sufficient time at the first transit hub for meals, rest, or optional exploration.

## 4. Scoring Formula

$$\text{Score} = (\text{Price} \times 0.6) + (\text{TotalDurationInHours} \times 40)$$

- **Lower score is better.**
- Price weight (0.6): student budget sensitivity.
- Duration weight (40): penalises excessively long journeys.
- `TotalDurationInHours` = total door-to-door flight time in decimal hours.

### Example

| Flight | Price (USD) | Duration (h) | Score                         |
|--------|-------------|--------------|-------------------------------|
| A      | $850        | 18.0         | 510 + 720 = **1,230**         |
| B      | $700        | 22.0         | 420 + 880 = **1,300**         |
| C      | $1,100      | 14.0         | 660 + 560 = **1,220** (wins)  |

## 5. Data Pipeline

1. Query SerpApi (`engine=google_flights`) for every combination of hub × date.
2. Parse `best_flights` and `other_flights` from each response.
3. Apply the minimum-first-layover filter (≥ 300 min).
4. Drop any result with no price.
5. Compute score for each surviving result.
6. Sort ascending by score; keep the top 50 globally.
7. Cache results for 1 hour (TTL = 3600 s) to avoid redundant API calls.

## 6. Views

### View 1 — Timeline
- Groups results by departure date.
- For each date, displays **only the single top-ranked flight** (lowest score).
- Useful for identifying the cheapest/fastest day to fly.

### View 2 — Leaderboard
- Displays all qualifying results (up to 50), sorted by score ascending.
- Includes a direct link to the corresponding Google Flights search page.
- Each row shows: Origin, Date, Airline, Dep. Time, Arr. Time, Price, Duration, Score, Layover detail.

## 7. API

- Provider: SerpApi
- Endpoint: `https://serpapi.com/search.json`
- Engine: `google_flights`
- Results per call: SerpApi returns up to ~10 best + additional other flights.
- Cache TTL: 3600 seconds (1 hour) per Streamlit session.
