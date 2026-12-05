# Risk model

> **This is a transparent baseline formula, not a validated flood forecast.** The parameters below
> were chosen to make the behaviour easy to read and test. They are **not calibrated against real flood
> records.** Use the scores to decide where to look first, not to decide that a place is safe or unsafe.

Code: `backend/app/risk_engine/` (`factors.py`, `model.py`, `config.py`, `explain.py`, `orchestrator.py`).
The scoring itself is pure Python with no database access, so it is easy to test and to replace.

## 1. The formula

Each cell gets six **factor scores**, each from 0 to 100, then a weighted average:

```
score = sum( factor_score_i x effective_weight_i ) / 100
```

Default weights (they must total exactly 100 when saved through the API):

| Factor | Weight | What raises the factor score |
|---|---:|---|
| Rainfall | 30 | Heavier rain now and more rain accumulated |
| Water level | 20 | River or tide gauge close to its danger level |
| Elevation | 15 | Lower ground compared with the rest of the city |
| Drainage | 15 | Low capacity, poor condition, blocked drains |
| Past floods | 15 | Recent and severe flood events in the cell |
| Citizen complaints | 5 | Recent reports (verified count fully, unverified count little) |

The result is rounded to one decimal and always kept between 0 and 100.

## 2. How each factor is scored

All numbers below are the **defaults** in `FactorParams` and can be changed (as a new version) in
**Model settings** or through `PUT /config/model`.

| Factor | Calculation |
|---|---|
| **Rainfall** | `60% x min(intensity / 50 mm/h, 1) + 40% x min(accumulated / 200 mm, 1)` |
| **Water level** | Scaled between `0.5 x danger level` (score 0) and the danger level (score 100). A gauge applies to its own cell and to cells within **2 H3 rings**; the nearest gauge wins. No known danger level means the factor is *missing*, not zero. |
| **Elevation** | `1 - (elevation - city min) / (city max - city min)`. The lowest cell scores 100. |
| **Drainage** | `0.5 x (100 - capacity score) + 0.5 x condition penalty` (GOOD 0, FAIR 25, POOR 60, FAILED 90), plus 25 if blocked, capped at 100. |
| **Past floods** | Each flood in the last 10 years adds `severity / 5` halved every 5 years of age. The sum is divided by 3 (so about three recent severe floods give 100). |
| **Complaints** | Within the last 24 h: verified count 1, unverified count 0.25 each but at most 1 in total. Divided by 5. Unverified reports are never treated as confirmed flooding. |

## 3. Missing and old data

This is the part that matters most for safety.

- **Missing data is left out, never counted as zero risk.** The weights of the factors that do
  have data are rescaled to total 100. Example: with no drainage or elevation data, the remaining four
  factors share 100 points.
- **No live reading, no high score.** If there is neither a current rainfall nor a current
  water-level reading, the score is **capped at 49** (flag `NO_LIVE_DATA`). Past floods, terrain and drains
  alone can never make a cell High or Critical.
- **One data type is not enough.** If fewer than `min_factors_for_full_score` factors (default 2)
  have data, the score is capped at the same value (flag `INSUFFICIENT_FACTORS`), because re-scaling
  would otherwise give that single reading 100% of the weight. Confidence is not changed by this cap.
  Set the parameter to 1 to switch the guard off.
- **No data at all** gives category `NO_DATA` and no score. It is shown grey, never green.
- **Stale readings** (rainfall older than 3 h, water level 6 h, drainage 90 days, complaints 24 h)
  get the flag `STALE:<factor>` and count for less in the confidence.

## 4. Confidence

```
confidence = 100 x coverage x freshness
coverage   = weight of the factors that have data / weight of all factors
freshness  = weighted average of 0.5 ^ (age / half-life)   (1.0 for data that never ages)
```

Half-lives: rainfall 1 h, water level 2 h, drainage 30 days, complaints 6 h; elevation and past floods
do not age. A cell with `confidence < 50` (configurable) gets the flag `LOW_CONFIDENCE`, a **Low
confidence** badge everywhere it is shown, and the alert made from it carries the same badge.

## 5. Categories

| Category | Default score range |
|---|---|
| Low | 0 to 24 |
| Moderate | 25 to 49 |
| High | 50 to 74 |
| Critical | 75 to 100 |

Limits are inclusive whole numbers (24.9 is still Low, 25.0 is Moderate) and must be strictly
increasing and below 100. They are configurable under **Model settings**.

## 6. Explanations

Every score stores a plain-language explanation in English **and** Marathi, built from a message
catalogue (`app/translations/catalog.py`), for example: *"Risk score 75.8 (Critical), confidence 88%.
Main contributors: rainfall (24.8), ground elevation (14.4), drainage (14.3). ... Decision-support
estimate from a baseline formula. Not an official warning."* The detail view also lists every factor
with its score, the weight actually used, the points it added and whether its data is current,
stale or missing.

## 7. Versioning and reproducibility

- Weights and factor parameters live in `risk_model_configurations`. Saving a change **inserts a new
  version** and makes it active; old versions stay.
- Thresholds live in `risk_thresholds` (same idea).
- Each `risk_scores` row stores the configuration id, the threshold id and a JSON **snapshot of the
  inputs**, so any score can be recomputed and explained later.
- A change queues a full recalculation. Older scores are not rewritten.

## 8. Rules that tests enforce (`backend/tests/test_risk_engine.py`)

1. Lower elevation gives a higher score.
2. Worse drainage gives a higher score.
3. More rain gives a higher score.
4. A higher water level gives a higher score.
5. Past floods matter but cannot dominate; history alone can never become Critical.
6. Unverified complaints are not treated as confirmed flooding.
7. Missing factors are excluded and the remaining weights rescaled; missing is never zero risk.
8. Stale data lowers confidence.
9. Scores stay between 0 and 100.
10. Low confidence is flagged and explained, and the threshold is configurable.

Also tested: weights must total 100, a zero weight is ignored, the same inputs always give the same
score, and changing the weights changes the next score.

## 9. Known weaknesses (read before relying on it)

- **Not validated.** No comparison with real flood events has been made.
- **Sparse data limits both scores and alerts.** A single data type is capped at 49 (see section 3),
  and a low-confidence score does not open a *new* alert, with one exception: **corroborated live
  signal**. If rainfall and water level both have usable, non-stale readings within one freshness
  half-life (60 and 120 minutes by default), and each reaches the alert level on its own, the alert is
  allowed (flag `LIVE_CORROBORATED`). The alert keeps its Low confidence badge and its reason says why
  it was allowed. This needs two live factors, so a single reading can never use it. It is controlled
  by `corroborated_live_alerts` (default true). Other low-confidence combinations, for example rainfall
  with terrain data only, still raise no alert until more data arrives or an operator lowers
  `low_confidence_threshold`. A faulty gauge together with heavy rain could still cause a false alert.
- **"No past floods" counts as data once any flood archive exists.** A cell without live readings then
  scores Low with Low confidence instead of `NO_DATA`.
- **Gauge influence is a simple ring distance**, not hydrology.

## 10. Plugging in a different model

`risk_engine/model.py` defines the `RiskModel` protocol (`score(inputs, config, thresholds, now)`).
A machine-learning model can implement it and be passed to the orchestrator. Alerts, storage,
explanations and the API do not change.
