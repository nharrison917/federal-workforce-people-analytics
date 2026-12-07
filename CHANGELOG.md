# Changelog

Project built with Claude Code (Anthropic) directing code and SQL, reviewed by Nick Harrison. See `docs/ai_use.md`.

## Stage 00: Scope and setup (2026-12-03)

- Repo scaffold, `.gitignore`, `.gitattributes`, `requirements.txt`, Python 3.13 `.venv`.
- `src/00_api_inventory.py`: lists all FWD file versions per dataset and writes `docs/reference/api_inventory/`.
- Person-identifier gate **passed** (none exists), so the segment-level rate design stands.
- Overturned plan constraint 2: data starts in 2005 (Employment monthly from 2011-06).
- Found 47% salary redaction, concentrated in Defense/DHS/DOJ.
- Recorded decisions D7-D14 in PLAN.md and findings in `docs/data_notes.md`.
- Decided time window Oct 2017 - Aug 2026 (D2) and redaction-aware scope (D1): government-wide for headcount and attrition, low-redaction agencies for pay and modeling.
