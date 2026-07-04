Read `docs/SPEC.md` before doing anything.

`docs/SPEC.md` is the single source of truth for scope and schema. Key rules:

- Canonical fact-table schema lives in `src/schema.py` — don't fork it.
- `ref/` tables are hand-maintained and version-controlled.
- `data/raw/` is local-only and git-ignored; never push raw microdata.
- Build order is a vertical slice: Spain end-to-end first (SPEC §10).
- No downloads until a country slice is being implemented.
