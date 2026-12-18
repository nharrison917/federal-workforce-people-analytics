# Federal Workforce People Analytics

A People Analytics workforce report built on public, record-level U.S. federal HR data from OPM's [Federal Workforce Data](https://data.opm.gov), covering headcount, attrition, hiring, and pay. It includes defined KPIs, a documented validation trail, statistical rate modeling in Python, and a multi-page Power BI report.

## Key findings

- **The 2025–26 workforce reshaping drove exits to 2.1× what earlier patterns predict.** The Deferred Resignation Program accounts for about 70% of the voluntary excess. Without it, voluntary exits still ran 1.3× expected, and the excess fell mostly on administrative and professional roles. *Source: [model notes §3.3](docs/model_notes.md)*
- **Leavers earn less than colleagues in the same role who stay.** Within the same grade, occupation and tenure band, voluntary leavers earn about $2,200 less than those who stay. This is a description of the gap, not evidence that pay causes exits. *Source: [model notes §3.5](docs/model_notes.md)*
- **The numbers reproduce OPM's own published figures.** Across 234M employee-month records, headcount matches OPM's Table Builder exactly and monthly separations and hires are within 0.32% in the months checked. *Source: [validation log, check E4](docs/validation_log.md)*

## Power BI report

![Workforce Overview page](reports/screenshots/Workforce%20Overview%20121826.png)
*Workforce Overview: headcount, separation and hire rates, the monthly headcount trend by period, and the workforce by occupation, grade, tenure and age.*

![Attrition page](reports/screenshots/Attrition%20121826.png)
*Attrition: separation rates by category, length of service and department, with Deferred Resignation Program exits shown separately.*

**Status:** pipeline, validation and modeling complete; 2 of 4 Power BI pages built (Workforce Overview, Attrition); remaining pages in progress. See [PLAN.md](PLAN.md) for the full plan and [CHANGELOG.md](CHANGELOG.md) for progress.

Built with Claude Code (Anthropic) directing code and SQL, reviewed by Nick Harrison.
