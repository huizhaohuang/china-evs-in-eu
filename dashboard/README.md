# Dashboard (SPEC §8) — scaffold

Streamlit app, **decoupled from the ETL**. It reads only committed derived tables:

- `data/processed/view_china_brand_totals.csv` — all-powertrain China-brand units
  per country/period/tier (the like-for-like cross-country measure; **includes IT**).
- `data/processed/view_china_xev_split.csv` — BEV/PHEV/EREV split per
  country/period/tier (**ES/NL/DE only**; IT excluded, footnoted).
- `ref/events.csv` — EU tariff reference lines (BEV-scope only).

Additional view CSVs it reads:

- `data/processed/view_china_brand_totals_by_brand.csv` — brand × model_raw ×
  powertrain (powers the brand & model drill-downs).
- `data/processed/market_totals.csv` — per country/period total passenger-car
  registrations (the **share** denominator).

It never touches the pipeline, raw microdata, or the combined registrations table.
Chart builders live in `charts.py` (no streamlit) so they also render headlessly.

## Run

```bash
pip install -r dashboard/requirements.txt
streamlit run dashboard/app.py
# headless preview of view 1 & 4 -> dashboard/_preview/*.{html,png}
python dashboard/render_preview.py
```

Hosting target: Streamlit Community Cloud (push-to-deploy from GitHub).

## State (all six §8 views implemented, pre-styling)

1. **Cross-country overview** (landing) — all-powertrain China-brand **units AND
   share** by country, monthly; tier toggle; absent history shows as gaps, not
   zeros; no tariff lines (not BEV-scope).
2. **Brand drill-down** — pick brands / top-N → units over time; powertrain split
   (IT `unknown` excluded, footnoted).
3. **Model drill-down** — raw model names within a brand/country, labelled "not
   harmonised across markets" (§2).
4. **BEV vs PHEV split** — ES/NL/DE only (IT-excluded footnote); stacked BEV vs
   PHEV(incl. EREV) over time; **tariff lines drawn here** (BEV-scope). The
   post-2024 PHEV pivot is visible in ES (2019+) and DE (2021+).
5. **Per-country** — that country's three tiers over time + BEV-scope tariff lines
   + `content/<cc>.md` context card (stub).
6. **Sources & licenses** — per-source attribution/license/link + coverage table.

**§4 tier toggle** (T1/T2/T3) in the sidebar; **coverage-honesty banner** on every
view (ES 2019-01, DE 2021-01, IT 2025-10, NL 2026-01 — never uniform).

Next: styling.
