"""Download a privacy-minimised weekly snapshot from NYC Open Data."""
import argparse
import csv
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "nyc311_sample.csv"
META = ROOT / "data" / "provenance.json"
ENDPOINT = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"
FIELDS = ("created_date", "closed_date", "agency", "complaint_type", "borough", "open_data_channel_type")
START = datetime(2025, 8, 4, 10)
WEEKS = 16
LIMIT = 900

def get_slice(i):
    # Six windows start on Monday, ..., Saturday, then rotate; four start times.
    start = START + timedelta(weeks=i, days=i % 6, hours=(i % 4) * 2 - 3)
    stop = start + timedelta(hours=2)
    where = f"created_date >= '{start.isoformat()}' AND created_date < '{stop.isoformat()}'"
    url = ENDPOINT + "?" + urlencode({
        "$select": ",".join(FIELDS), "$where": where,
        "$order": "created_date ASC, unique_key ASC", "$limit": LIMIT,
    })
    for attempt in range(3):
        try:
            req = Request(url, headers={"User-Agent": "ResolveAI-portfolio-demo/1.0"})
            with urlopen(req, timeout=35) as resp:
                rows = json.load(resp)
            if not isinstance(rows, list) or not rows:
                raise ValueError(f"Unexpected empty/non-list sample for {start}")
            return rows, {"start_nyc": str(start), "end_nyc": str(stop), "rows": len(rows)}
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(1 + attempt)

def download(path=DATA, meta=META):
    with ThreadPoolExecutor(max_workers=4) as pool:
        slices = list(pool.map(get_slice, range(WEEKS)))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for rows, _ in slices:
            writer.writerows(rows)
    tmp.replace(path)
    meta.write_text(json.dumps({
        "dataset": "NYC Open Data | 311 Service Requests from 2020 to Present",
        "dataset_id": "erm2-nwe9", "endpoint": ENDPOINT, "fields": list(FIELDS),
        "retrieved_at_utc": datetime.now(__import__("datetime").timezone.utc).isoformat(),
        "slice_row_limit": LIMIT, "slices": [s for _, s in slices],
        "snapshot_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "rows": sum(len(rows) for rows, _ in slices)
    }, indent=2) + "\n")
    print(f"Saved {sum(len(rows) for rows, _ in slices):,} reduced rows to {path.name}")

if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    download()
