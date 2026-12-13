---
name: scope2-baseline
description: Extract electricity bills and compute Scope 2 baseline with QA flags
---
- Extract per bill: period, kWh, cost, tariff band. Keep file and page as source.
- Scope 2 (location-based) = kWh x grid factor from the market config.
  Record the factor's source and year in the output.
- Use kWh, not currency. Flag kWh vs MWh mismatches.
- QA flags: missing months, duplicates, spikes, totals that don't reconcile.
- Completeness = months with data / 12. Compare to gates.yaml; block if below.
- Tag every value measured | estimated | assumed.
