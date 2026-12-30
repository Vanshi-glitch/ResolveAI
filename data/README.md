# Data snapshot

Source: [NYC Open Data · 311 Service Requests from 2020 to Present](https://data.cityofnewyork.us/Social-Services/311-Service-Requests-from-2020-to-Present/erm2-nwe9), dataset ID `erm2-nwe9`. Use is subject to [NYC Open Data Terms of Use](https://data.cityofnewyork.us/stories/s/Terms-of-Use/k9k7-3cje). NYC’s [technical standards](https://cityofnewyork.github.io/opendatatsm/publicpolicies.html) describe public reuse and source/version/modification attribution.

The included CSV is a modified, column-reduced snapshot from that dataset, sampled for a local student demonstration. The six included fields are `created_date`, `closed_date`, `agency`, `complaint_type`, `borough` and `open_data_channel_type`. A source request ID is used to break sort ties on the server but never fetched, stored or displayed. No exact locations, names, contact details, or free-text incident descriptions are collected. The displayed local row identifier links to this snapshot only.

For the fixed window dates, source endpoint, retrieval time, row counts and snapshot SHA-256, see [provenance.json](provenance.json). The CSV is a non-random capped sample; all 16 windows hit the 900-row cap. Source data can be corrected after retrieval. Re-running the download is useful for reproducibility of the **sampling method**, not guaranteed reproduction of identical rows.
