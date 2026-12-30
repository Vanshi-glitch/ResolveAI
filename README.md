# ResolveAI · Incident Intelligence

A data analytics and applied-ML portfolio project built on **real NYC 311 public data**. ResolveAI estimates, when a service request is opened, its risk of not being closed within a **demo target of 72 elapsed hours**. A compact dashboard replays historical queues, explains the model's scores, and exports a shortlist for review.

**This is a portfolio demonstration, not a live city service or an NYC service guarantee.** It does not use BDO systems or private data.

![ResolveAI dashboard showing sample counts, weekly trend and queue](docs/dashboard.png)

## Run locally

Requires Python **3.12** (tested). GitHub Actions uses the same version. No API keys or account.

```bash
python -m venv .venv
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m resolveai.app
```

Open <http://127.0.0.1:8000>. The app trains on the bundled snapshot at startup. It does not need a network connection after installing dependencies. To change the port: `python -m resolveai.app --port 9000`.

1. Change the **Sampled week** to compare the three held-out historical weeks.
2. Open the **Priority queue**, choose a state, then click a request type to see what raised or lowered its estimated late risk.
3. Use **Try a new request** to score a hypothetical case and see its explanation.
4. Download the selected queue state as a CSV or copy the weekly brief.

## What it measures

- A request is **on time** if it has a recorded close timestamp at or before 72 elapsed hours. At 72 hours exactly it is still on time. If it is recorded closed later or has no close timestamp after its deadline could have passed, it is **late** in this demonstration.
- The **weekly actual late rate** looks back at eventual outcomes for the selected opening week. The **replay queue** instead shows only held-out requests opened and still open at the replay timestamp, using the observed lifecycle to reconstruct open status. Earlier sample windows appear in the retrospective outcome chart but are not rescored as replay cases.
- The queue ranks requests already past their deadline first, then sorts by **estimated creation-time late risk**. The score is not increased by the fact a ticket is now overdue. State filters show up to 60 matching requests. The CSV exports the same ranked subset.
- The weekly summary is deterministic, based on counts and rates. No generative AI or external model is used.

## Data and architecture

```mermaid
flowchart LR
    A[NYC Open Data · 311 SODA API] -->|Only six fields| B[Versioned reduced CSV]
    B --> C[Data quality and 72h label]
    C --> D[Time split: train, validation, test]
    D --> E[One-hot encoding and logistic regression]
    D --> F[Training prevalence baseline]
    E --> G[Validation selects watch threshold]
    G --> H[Later holdout evaluation]
    F --> H
    C --> I[Historical queue replay]
    E --> I
    H --> J[Local JSON API]
    I --> J
    E -->|Coefficient contributions| J
    J --> K[Responsive web dashboard and CSV]
```

Stack: Python, pandas, scikit-learn, HTML/CSS and vanilla JavaScript. The Python standard library serves the loopback-only demo API. No model binaries or database are required; nothing is sent externally by the app.

[NYC Open Data · 311 Service Requests from 2020 to Present](https://data.cityofnewyork.us/Social-Services/311-Service-Requests-from-2020-to-Present/erm2-nwe9) (dataset `erm2-nwe9`) supplies the public source. `resolveai.data` requests only timestamps, agency, complaint type, borough and channel. **No addresses, coordinates, descriptions, NYC request IDs, names or other personal contact fields** are bundled. Display IDs are local row numbers. Read [data/README.md](data/README.md) and review the retrieval date, window bounds and checksum in [provenance.json](data/provenance.json).

```bash
# Optional: refresh the original fixed windows from NYC Open Data.
# The source can revise records, so keep the bundled snapshot for exact comparison.
python -m resolveai.data
python -m resolveai.model
python -m unittest discover -s tests -v
```

## Model and measured results

Train/validation/test are chronological, not random: **8,995 / 2,700 / 2,700** model-ready rows. Five of the 14,400 fetched rows were excluded by timestamp/eligibility checks. Rows whose deadline crosses a split boundary are excluded from that earlier cohort. The test set spans three November 2025 windows and was not used to fit encoding, model weights or the decision threshold.

The model uses agency, complaint type, borough, channel, opening weekday and opening hour band. Actual close date and status are excluded. A regularized logistic regression uses one-hot encoding; low-frequency groups are pooled using training data only and unseen levels are ignored. Its threshold (0.26) maximizes F1 on validation, not on test. The prevalence baseline predicts the training late rate for every row and its threshold is also chosen separately on validation. The model scores have **not** been independently calibrated.

| Later test set | Logistic regression | Prevalence baseline |
| --- | ---: | ---: |
| ROC-AUC | 0.9391 | 0.5000 |
| Average precision | 0.8766 | 0.3593 |
| Precision | 0.7640 | 0.3593 |
| Recall | 0.9144 | 1.0000 |
| F1 | 0.8325 | 0.5286 |
| Brier loss, lower is better | 0.0911 | 0.2302 |

The test late rate was 35.93%. At the selected threshold, the model correctly flagged 887 late rows, missed 83 late rows, and flagged 274 on-time rows. These are observed sample results, not citywide estimates or service commitments. Full values, timestamps and confusion matrices are in [docs/metrics.json](docs/metrics.json).

### How to explain it in an interview

> I built a dashboard that replays a public incident queue and uses a simple model to identify cases likely to miss a 72-hour demo target. I excluded outcome fields from prediction, tested the model on later weeks, and compared it with always estimating the training late rate. The dashboard shows both the numeric score and which request features moved it up or down.

The model adds an intercept and one signed coefficient per known one-hot input, then applies the logistic sigmoid. A positive coefficient increases the score holding other inputs fixed. An explanation shows that additive decomposition, **not** a causal finding or a promise about what the agency will do.

### Limitations

- The sample contains the first 900 records in each of 16 bounded, two-hour NYC-local windows, not every request or a random sample. Day, time and agency mix can change results. The test is only three such windows; no external or subgroup robustness is claimed.
- SODA fields are from a later extract. Agency, complaint type and similar fields could have been updated after posting; these are creation-time proxies, not a field-level history. Outcome variables are never used as predictors, but reliable production assessment would need real intake snapshots.
- Closure is a reported administrative timestamp, not a guarantee of resolution quality. Missing close time after maturity is treated as late. The app cannot detect missing or delayed closure records.
- A model coefficient can reflect reporting differences or systemic inequities. Do not use it to dispatch services or withhold service. Operational use would require owner approval, coverage checks, calibration, monitoring and human oversight.

## API examples

```bash
curl http://127.0.0.1:8000/healthz
curl http://127.0.0.1:8000/api/dashboard
curl 'http://127.0.0.1:8000/api/dashboard?week=2025-11-17'
curl http://127.0.0.1:8000/api/metrics
curl http://127.0.0.1:8000/api/options
curl 'http://127.0.0.1:8000/api/queue.csv?state=Watch'
curl -H 'Content-Type: application/json' -d '{"agency":"NYPD","complaint_type":"Illegal Parking","borough":"QUEENS","open_data_channel_type":"ONLINE","created":"2025-11-20T11:15"}' http://127.0.0.1:8000/api/predict
```

The dashboard supplies local sample IDs to `/api/explain?id=…`. New-request scoring accepts exactly the four visible fields and the creation timestamp, only in the request body. No scoring inputs are retained; the response flags unseen categories. The app binds to localhost and is not designed as a public production API.

## Credits

Data: NYC Open Data, 311 Service Requests from 2020 to Present. This project is not affiliated with NYC. See the [NYC Open Data terms](https://data.cityofnewyork.us/stories/s/Terms-of-Use/k9k7-3cje); the code license, where applicable, does not relicense the underlying data.
