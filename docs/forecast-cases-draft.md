# Forecast cases for #86: DRAFT, awaiting owner approval

Owner's choices so far (2026-12-30): deadlines and forcing events; questions not
yet decided; a $25 cap. Nothing below has been run.

Each case runs twice, without and with its scheduled events, 3 runs each, next to
one direct model call. Estimated total about $15. Predictions are committed
before the question resolves and scored afterwards.

| # | Question (resolves) | Outcomes | Agents | Step, count | Scheduled events | Ends |
|---|---|---|---|---|---|---|
| 1 | Who wins Nigeria's presidential election? (16 Jan 2027) | Tinubu / Atiku / Obi / other or undecided | three campaigns, electoral commission, voter blocs | 2 days, 9 | campaign closes; polls open; results due | result declared |
| 2 | Fed decision, 27 Jan 2027 | +25bp / hold / other | chair, hawks, doves, incoming data, markets | 3 days, 10 | jobs report; inflation report; meeting day | decision announced |
| 3 | ECB decision, 4 Feb 2027 | hike / hold / cut | president, hawks, doves, incoming data, markets | 3 days, 12 | inflation flash; meeting day | decision announced |
| 4 | US funding by 19 Mar 2027 | full-year bills / another stopgap / shutdown | House, Senate, White House, appropriators | 1 week, 11 | new Congress seated; budget request; funding expires | law signed or lapse |
| 5 | Does New Glenn fly by 31 Mar 2027? | flies and succeeds / flies and fails / no flight | company, regulator, range, customers | 1 week, 13 | licence review; launch window; quarter ends | launch or 31 Mar |

Rules for every case:

- Each outcome has its own state flag; the last scheduled event requires the
  agents to set one.
- No random shocks.
- Agents represent institutions and campaigns; they do not invent quotes.
- Starting facts are taken from primary sources and dated before the run.

Before running:

- Check every date and starting fact against primary sources. The search results
  behind this draft were mostly third-party pages.
- Case 1 must be run and committed before 16 January.
- `backtest` needs `actual_outcome` to be optional, so unresolved cases can be
  recorded now and scored later.
