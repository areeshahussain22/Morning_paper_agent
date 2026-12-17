# Memory ON vs OFF (same fixtures, same settings, fallback model)

| Case | Expected outcome (declared before run) | Expected by mode | Memory ON | Memory OFF |
|---|---|---|---|---|
| A repeat suppression | No article shown on day 1 reappears on day 2. | memory ON: pass. memory OFF: expected FAIL (tech feed still lists day-1 items; without reading history they are shown again). | PASS | PASS |
| B feedback adaptation | The business AI item b6 (similar to the two disliked ones) is NOT in the top-3 positions. | memory ON: pass. memory OFF: UNCERTAIN/mixed (recency-only ranking has no reason to demote it, but ties are resolved by id). | PASS | FAIL |
| C correction applied | Edition contains a renewable-energy item and excludes the climate-only heatwave item (s6). | memory ON: pass. memory OFF: expected FAIL on exclusion (no profile, so s6 is just another recent item). | PASS | FAIL |

Memory ON: 3/3 successes. Memory OFF: 1/3 successes.

Memory-OFF day-2 titles: New AI safety evaluation toolkit released for developers; Analysts again question AI spending plans; Solar installer expands as renewable energy demand grows; Renewable energy output tops coal for first time in monthly data; Heatwave breaks climate records in southern region; Laptop makers add on-device AI features

Memory-ON day-2 titles: Renewable energy output tops coal for first time in monthly data; Quantum computing start-up demonstrates 12-qubit chemistry simulation; Solar installer expands as renewable energy demand grows; Quantum computing roadmap targets 1,000 logical qubits; New AI safety evaluation toolkit released for developers; Laptop makers add on-device AI features