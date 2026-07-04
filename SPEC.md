# china-evs-in-eu — Project Spec

> Save this at `docs/SPEC.md`. Let the VS Code agent generate an `AGENTS.md`
> whose first line is: "Read `docs/SPEC.md` before doing anything."
> This file is the single source of truth for scope and schema.

## 1. Goal

Track monthly registrations of **Chinese-brand electrified passenger cars** across
selected European markets, by country / brand / (model, best-effort) / powertrain,
to support reporting on Chinese OEM expansion and the EU tariff story.

This is a maintained data pipeline, not a one-off script. Optimise for:
re-runnable monthly, transparent provenance, easy to add a country later.

## 2. Scope (phase 1)

- **Countries:** Spain (ES), Germany (DE), Italy (IT), Netherlands (NL).
  Build to add UK / FR / others later without schema changes.
- **Vehicle class:** passenger cars only (exclude LCV / vans / heavy / buses).
- **Powertrain (xEV) — headline set = BEV + PHEV + EREV.**
  HEV (non-plug-in hybrid) is captured but flagged separately and **excluded
  from the headline "xEV" aggregate by default.** Keep ICE/other as `other`
  so totals reconcile.
- **Cross-country EREV comparability.** EREV is only separable where the source
  natively codes range-extenders (ES: REEV→EREV). Where it doesn't (NL: folds into
  OVC-HEV→PHEV), EREV is unrecoverable at brand level and those units sit in PHEV —
  i.e. the same range-extender car is EREV in one market, PHEV in another. Rule:
  the **cross-country headline split is BEV vs PHEV (incl. EREV)**; show a separate
  EREV slice only for countries that code it, with a footnote. Never present a
  cross-country EREV total as complete. A model-level EREV override table (e.g.
  Voyah Free, Leapmotor REEV, Li Auto) can reclassify later if model-level is added.
- **Time range:** collect from **2019-01** where available (cheap to over-collect;
  expensive to backfill later). Display windows decided downstream:
  rise narrative 2020+, new-brand granularity & BEV→PHEV pivot 2023+.
- **Granularity:** brand-level is the backbone (must be robust). Model-level is a
  best-effort overlay (needs cross-country model-name harmonisation).

## 3. Canonical fact table (the spine everything feeds)

One tidy row = (country, month, brand, powertrain, [model]) → units.

| field              | type    | notes |
|--------------------|---------|-------|
| country            | str     | ISO-2: ES/DE/IT/NL |
| period             | str     | `YYYY-MM` |
| brand_raw          | str     | as it appears in the source |
| brand              | str     | normalised, joins to brands.csv |
| is_china           | bool    | from brands.csv |
| china_group        | str?    | parent group if Chinese (BYD, SAIC, Geely, Chery, Stellantis-Leapmotor JV, …) |
| china_category     | str?    | `brand` / `rebadge` / `owned` (see §4) |
| powertrain_raw     | str     | source's native fuel/energy label |
| powertrain         | enum    | BEV / PHEV / EREV / HEV / other / UNKNOWN |
| model_raw          | str?    | nullable |
| model              | str?    | nullable, harmonised |
| units              | int     | registrations |
| reg_basis          | str     | `new` (default). Flag anything else, e.g. self-registration |
| source             | str     | short source id (dgt / kba / mit / rdw) |
| vintage            | str     | when the figure was pulled; sources revise |

Output: `data/processed/registrations.parquet` (+ a CSV mirror for the dashboard).
Keep `data/raw/<source>/<period>/…` immutable; never edit raw files in place.

## 4. Reference tables (hand-maintained, version-controlled)

### `ref/brands.csv`
`brand_raw_pattern, brand, group, ownership_country, is_china, china_category`

`china_category` (the definition decision — verified against JATO + EU regulators):
- `brand`    — Chinese-origin brand: BYD, MG/SAIC, Chery (Omoda/Jaecoo), Leapmotor,
  Xpeng, Nio, GWM/ORA, Lynk&Co, Deepal/Changan, Zeekr…
- `rebadge`  — European/legacy marque, Chinese product (a Chinese OEM behind a
  non-Chinese badge). Counted as Chinese by JATO and by the Italian competition
  authority (AGCM fined DR €6m for hiding Chinese origin). Examples:
    - Ebro — Chery JV, Barcelona (S700 = rebadged Chery Tiggo 7 Pro)
    - DR / EVO / Sportequipe / Tiger — DR Automobiles assembles Chery / JAC / BAIC /
      Dongfeng / Changan cars in Italy; underlying OEM varies by model
    - SWM — owned by Chinese group Shineray
- `owned`    — Chinese-owned but Western-engineered/perceived: Volvo, Polestar,
  Smart, Lotus.
- (`platform` retired — its only intended case, Volvo EX30, is already `owned`;
  "Chinese-made" is a country-of-manufacture axis we cannot see in registration data.)

For `rebadge`, the brand-house may be European, so put the underlying Chinese OEM in
`china_group` where single (Ebro→Chery, SWM→Shineray) or `mixed` for DR-group; keep
the European house identifiable in `brand`.

Three transparent headline tiers — present all three, labelled; do NOT collapse to one:
- T1 `brand`              → "Chinese brands" (default headline)
- T2 `brand` + `rebadge`  → "Chinese manufacturers" (the JATO definition)
- T3 + `owned`            → adds Chinese-owned Western brands (reference only)

Size must never drive classification: a brand goes in a tier on principle (origin),
not because its volume is material.

### `ref/powertrain_map.csv`
`country, powertrain_raw, powertrain`
Encodes each country's native energy labels → the canonical enum.
e.g. ES electric category codes, KBA Kraftstoffart, MIT alimentazione, RDW brandstof.
This table is where most of the per-country fuel-taxonomy mess gets absorbed.

## 5. Per-country sources & gotchas

- **ES — DGT monthly microdata (MATRABA).** Per-vehicle, has `marca`, `modelo`,
  fuel/electric category, date. Free, open. **Cleanest map to our schema → build
  this country FIRST.** Note: VIN dropped from public file since 2025-02 (we don't
  need it).
- **DE — KBA (FZ series).** Monthly by make/model, free. Watch **Eigenzulassungen
  (dealer self-registrations)** inflating figures → set `reg_basis` where flagged.
  Some tables are PDF/structured — parse carefully.
- **IT — MIT (Ministero), government open data.** Ministry releases monthly by
  make. **Source from MIT, not UNRAE** — UNRAE is a trade association and
  redistributing its compiled tables may be restricted; sourcing from MIT avoids
  that layer. Use UNRAE only as an optional internal cross-check, never as the
  published source. PDF parsing required.
- **NL — RDW open data (Gekentekende voertuigen).** Per-vehicle, Merk +
  Handelsbenaming + Datum tenaamstelling, CC-0, API. Very granular but ~large;
  we aggregate to monthly ourselves. Cleanest tech, so a good 2nd country.

General: sources publish **preliminary** figures that get **revised**; store
`vintage` and prefer latest. Respect attribution/licensing per source.

Per-country inference warning: the ES loader infers BEV when propulsion is electric
but the EV sub-category is blank, maps REEV→EREV, and FCEV→other. **These inference
rules are country-specific — re-verify them per country, do not clone blindly.** A
blank sub-category may hide a PHEV in another market. Record every such rule in the
loader and in `powertrain_map.csv`.

Known source limitations (document; never silently absorb):
- **DE / Eigenzulassungen:** KBA FZ 10.1 has no per-brand holder split, so dealer
  self-registrations cannot be isolated at brand level from free KBA data. That
  story needs a commercial source (e.g. Dataforce). Same free-data wall as UK/FR.
- **Sub-threshold brands:** sources lump small-volume marques into a misc bucket
  (e.g. KBA `SONSTIGE`) with no make, so a brand below the reporting threshold is
  invisible and slightly understates China T1. Track the misc bucket size per country
  and watch it when a new Chinese entrant appears.
- **EREV is ES-only:** NL and DE both fold range-extenders into PHEV (confirmed);
  only ES codes them natively. Treat cross-country EREV as unreliable (see §2).
- **IT / no powertrain dimension:** MIT's monthly government release is brand totals
  only — no fuel/alimentazione field at all (verified against the PDFs). The split
  exists only in ANFIA/UNRAE elaborations, which §5 forbids as a published source.
  So IT rows carry `powertrain = UNKNOWN`. Rule for UNKNOWN:
    - allowed ONLY where the source publishes no powertrain dimension;
    - included in brand / country / share / tier views (totals are real and
      reconcile to MIT's grand total);
    - **excluded, with a visible footnote, from every powertrain-split view**
      (BEV vs PHEV); never folded into a real powertrain; a test must assert
      UNKNOWN never appears in a powertrain-split aggregate.
  IT is therefore a **powertrain-degrade market** (brand totals free; BEV/PHEV split
  needs a paid source — JATO/Dataforce). ANFIA may be an INTERNAL cross-check only,
  never a published figure (a journalist cannot cite it).
- **IT ALTRE lower bound:** MIT lumps the long tail into `ALTRE`; small Chinese
  marques (Xpeng/Zeekr/Nio/SWM/Ebro…) may hide there, so IT China tiers are a lower
  bound — same sub-threshold issue as KBA `SONSTIGE`.

## 6. Tariff reference lines (for charts — verify exact dates before publishing)

EU anti-subsidy measures on Chinese **BEVs** (PHEV/EREV not covered — this is the
reason for the 2025 pivot to PHEV):
- 2023-10-04 — investigation initiated
- 2024-07-05 — provisional duties
- 2024-10-30 — definitive duties

Store in `ref/events.csv` so the dashboard can draw them.

## 7. Per-country context cards (editorial layer — sourced separately)

`content/<country>.md` (or `.json`), one per country, NOT pipeline data:
- `subsidy_covers_china`: does the national EV incentive include Chinese-brand /
  China-built cars? date-stamped, with source (time-varying & politically loaded)
- `domestic_oem_overview`: home OEMs and their exposure
- `market_size`, `china_share`, short narrative
These are drafted with sourcing in chat, not scraped. Leave as TODO stubs for now.

## 8. Dashboard (last; reads processed CSV, decoupled from pipeline)

**Publishing model: publicly hosted, single open link, no access control.**
- The hosted app serves the **aggregated derived table only**
  (country × brand × powertrain × month counts). **Raw per-vehicle microdata is
  never uploaded or redistributed** — it stays local under `data/raw/`.
- Every source is attributed per-source (see the dedicated view below).
- Non-commercial use (exploration / sharing with peers); the link is not monetised.
- Likely host: Streamlit Community Cloud (free, GitHub-linked, push-to-deploy).
  Pick the frontend later — don't couple it to the ETL.

Views:
1. Cross-country overview — China-brand units & share by country, over time.
   **Default metric = all-powertrain China-brand units**, the only like-for-like
   measure across all four (IT has no powertrain split). Never place IT's
   all-powertrain total beside ES/NL/DE xEV totals as if comparable.
2. Brand drill-down — a brand across all countries
3. Model drill-down — best-effort
4. BEV vs PHEV split — the pivot story. **Fuel-bearing sources only (ES/NL/DE);
   IT excluded with a footnote** (no government powertrain split).
5. Per-country page — time series with tariff reference lines + the context card
6. Data sources & licenses — per-source attribution, license, and link

**Coverage honesty:** free history depth is uneven — ES full (2019+), DE ~2021+
(after header-based parsing), IT and NL recent-only (months, not years; RDW is a
live snapshot and MIT/ACI publish no free monthly brand history). Every time-series
view must show each country's actual start month and never imply a uniform
multi-year series. Multi-year trend = ES (+DE); all-four views = recent window only.

**Charting rules (correctness, not cosmetics):**
- **Share metric** = all-powertrain China-brand units ÷ all-powertrain total market,
  per country/period (works for all four). Optional second metric for fuel-bearing
  sources only: China share of the BEV+PHEV market (ES/NL/DE).
- **Absent history renders as gaps, never zeros.** IT/NL have no pre-2025 data; a
  brand/country with no data for a month must be absent from the line, not drawn as
  0 — the time-series analog of "never force unclassified into a bucket."
- **Tariff reference lines** appear only on BEV-scope charts (the BEV-vs-PHEV split
  and per-country BEV series), never on all-powertrain charts.

Pipeline emits a clean tidy table; any frontend (Streamlit / static / notebook)
can sit on top.

## 9. Repo structure

```
ref/                 brands.csv, powertrain_map.csv, events.csv
content/             es.md, de.md, it.md, nl.md  (editorial)
data/raw/<source>/   immutable downloads
data/processed/      registrations.parquet + csv
src/loaders/         es.py, de.py, it.py, nl.py  (raw -> canonical rows)
src/normalize.py     brand & powertrain mapping
src/aggregate.py     -> monthly tidy table
src/pipeline.py      orchestrates a monthly run
dashboard/           (later)
docs/SPEC.md         this file
tests/               schema + mapping tests
```

**Committed vs local:** `data/raw/` is local-only (git-ignored) — raw microdata is
never pushed. The hosted dashboard reads **only** the aggregated table in
`data/processed/` (committed). `ref/`, `content/`, and `src/` are committed.

## 10. Build order (vertical slice, not horizontal)

1. Scaffold repo + empty ref tables + canonical schema + tests. **No downloads yet.**
2. **Spain end-to-end**: download one month → loader → normalize → aggregate →
   one chart. Let the real DGT file reshape the schema if needed. Lock the schema here.
3. Clone the pattern to NL, then DE, then IT.
4. Backfill history (2019→present) per country.
5. Dashboard.

**Principle:** wrangle real files early on ONE country so the schema is validated
against reality before it's cloned four times.