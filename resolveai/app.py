"""Local web dashboard and read-only JSON API; no account or secret required."""
import argparse
import csv
import io
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pandas as pd
from .data import DATA
from .model import CATEGORY, TZ, train

WEB = Path(__file__).with_name("web")
MAX_BODY = 4096

class Dashboard:
    def __init__(self, run):
        self.run = run
        self.data = run.cohort.copy()
        self.data["risk"] = run.risks(self.data)
        self.data["week"] = (self.data.created.dt.tz_localize(None).dt.normalize() - pd.to_timedelta(self.data.created.dt.weekday,unit="D")).dt.strftime("%Y-%m-%d")
        self.replay_data = self.data.loc[self.data.index.isin(run.test.index)]
        self.weeks = sorted(self.replay_data.week.unique().tolist())

    @staticmethod
    def existing(row, q, asof):
        elapsed = max(0, (asof-row.created).total_seconds()/3600)
        return {"id":int(row.name),"agency":row.agency,"request_type":row.complaint_type,"borough":row.borough,
                "queue_state":"Overdue" if row.due < asof else ("Watch" if row.risk >= q else "Routine"),
                "risk":round(float(row.risk),4),"elapsed_hours":round(elapsed,1),
                "created":row.created.isoformat(),"due":row.due.isoformat()}

    def summary(self, week=None):
        week = week or self.weeks[-1]
        if week not in self.weeks:
            raise ValueError("Choose a week in the sample")
        d = self.data
        w = d.loc[d.week == week]
        asof = w.created.max().floor("min")+pd.Timedelta(minutes=1)
        q = self.run.report["validation_f1_threshold"]
        r = self.replay_data
        queue = r[(r.created <= asof) & (r.closed.isna() | (r.closed > asof))].copy()
        queue["is_overdue"] = queue.due < asof
        queue.sort_values(["is_overdue","risk","created"],ascending=[False,False,True],inplace=True)
        overview = queue.head(60)
        watch = ~queue.is_overdue & (queue.risk >= q)
        by_state = {
            "Overdue": queue.loc[queue.is_overdue], "Watch": queue.loc[watch],
            "Routine": queue.loc[~(queue.is_overdue | watch)]
        }
        t = d.groupby("week",sort=True).late.agg(["size","mean"]).reset_index()
        agencies = w.groupby("agency").late.agg(["size","mean"]).sort_values("size",ascending=False).head(7)
        return {
            "week":week,"weeks":self.weeks,"as_of":asof.isoformat(),"threshold":q,
            "cards":{"sampled":len(w),"actual_late_rate":round(float(w.late.mean()),4),
                "open_at_replay":len(queue),"watch_at_replay":int((~queue.is_overdue & (queue.risk>=q)).sum()),
                "overdue_at_replay":int(queue.is_overdue.sum())},
            "trend":[{"week":r.week,"n":int(r.size),"late_rate":round(float(r.mean),4)} for r in t.itertuples(index=False)],
            "agency":[{"agency":a,"n":int(r["size"]),"late_rate":round(float(r["mean"]),4)} for a,r in agencies.iterrows()],
            "queue":[self.existing(row,q,asof) for _,row in overview.iterrows()],
            "queues_by_state": {name:[self.existing(row,q,asof) for _,row in subset.head(60).iterrows()]
                                 for name,subset in by_state.items()},
            "summary":f"Of {len(w):,} sampled requests in the week of {week}, {int(w.late.sum()):,} ({w.late.mean():.1%}) were not closed within the demo target. At the sampled replay time, {len(queue):,} requests from the holdout windows were open, including {int(queue.is_overdue.sum()):,} already past 72 hours. Prioritise verifying overdue items, then review the watch queue.",
        }

    def explain(self, row_id):
        try:
            d = self.data.loc[[int(row_id)]]
        except (KeyError,ValueError):
            raise ValueError("Unknown sample request")
        return self.run.explanation(d)

    def predict(self, body):
        # Accept only creation-time fields. Outcome fields are never scored.
        if not isinstance(body,dict) or set(body)!=set(CATEGORY+["created"]):
            raise ValueError("Provide agency, complaint_type, borough, open_data_channel_type and created")
        for k,v in body.items():
            if not isinstance(v,str) or not (1 <= len(v) <= 150):
                raise ValueError(f"Invalid {k}")
        try:
            stamp = pd.Timestamp(body["created"])
            stamp = stamp.tz_localize(TZ, ambiguous="NaT", nonexistent="NaT") if stamp.tzinfo is None else stamp.tz_convert(TZ)
        except (ValueError, TypeError, OverflowError, KeyError):
            raise ValueError("created must be an unambiguous ISO date and time")
        if pd.isna(stamp) or not 2000 <= stamp.year <= 2100:
            raise ValueError("created must be a real date between 2000 and 2100")
        d = pd.DataFrame([{**{k:body[k].strip() or "Unknown" for k in CATEGORY},"created":stamp}])
        res = self.run.explanation(d)
        res["unknown_categories"] = [k for k in CATEGORY if body[k].strip() not in self.run.options[k]]
        res["threshold"] = self.run.report["validation_f1_threshold"]
        res["priority"] = "Watch" if res["risk"] >= res["threshold"] else "Routine"
        return res

    def csv(self, week=None, state=None):
        data = self.summary(week)
        out=io.StringIO()
        headers=["id","agency","request_type","borough","queue_state","risk","elapsed_hours","created","due"]
        writer=csv.DictWriter(out,fieldnames=headers)
        writer.writeheader()
        rows = data["queue"] if not state or state == "all" else data["queues_by_state"].get(state)
        if rows is None:
            raise ValueError("Invalid queue state")
        for row in rows:
            # Guard exported categorical cells against spreadsheet formula injection.
            writer.writerow({k:"'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v
                             for k,v in row.items()})
        return out.getvalue()

def handler(dashboard):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ResolveAI"
        def send(self, content, kind="application/json; charset=utf-8", status=200, attachment=None):
            data = content if isinstance(content,bytes) else (content if isinstance(content,str) else json.dumps(content,allow_nan=False)).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type",kind)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; base-uri 'none'; frame-ancestors 'none'")
            if attachment:
                self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            target = urlsplit(self.path)
            query = parse_qs(target.query)
            one = lambda key: query.get(key,[None])[0]
            assets = {"/":("index.html","text/html"),"/style.css":("style.css","text/css"),
                      "/app.js":("app.js","text/javascript")}
            try:
                if target.path in assets:
                    src,ctype = assets[target.path]
                    self.send((WEB/src).read_bytes(),ctype+"; charset=utf-8")
                elif target.path=="/healthz":
                    self.send({"status":"ok"})
                elif target.path=="/api/dashboard":
                    self.send(dashboard.summary(one("week")))
                elif target.path=="/api/explain":
                    self.send(dashboard.explain(one("id") or ""))
                elif target.path=="/api/metrics":
                    self.send(dashboard.run.report)
                elif target.path=="/api/options":
                    self.send(dashboard.run.options)
                elif target.path=="/api/queue.csv":
                    self.send(dashboard.csv(one("week"),one("state")),"text/csv; charset=utf-8",attachment="resolveai-priority-queue.csv")
                else:
                    self.send({"error":"Not found"},status=404)
            except (ValueError, TypeError) as e:
                self.send({"error":str(e)},status=400)

        def do_POST(self):
            if self.path!="/api/predict":
                self.send({"error":"Not found"},status=404)
                return
            if self.headers.get_content_type()!="application/json":
                self.send({"error":"Send application/json"},status=415)
                return
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0 < length <= MAX_BODY:
                    self.send({"error":"Expected a JSON body of 1–4096 bytes"},status=413)
                    return
                raw=json.loads(self.rfile.read(length).decode("utf-8"))
                self.send(dashboard.predict(raw))
            except (ValueError,UnicodeError) as e:
                self.send({"error":str(e)},status=400)
    return Handler

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8000)
    parser.add_argument("--data",type=Path,default=DATA)
    args=parser.parse_args()
    dash=Dashboard(train(args.data))
    with ThreadingHTTPServer(("127.0.0.1",args.port),handler(dash)) as server:
        print(f"ResolveAI ready: http://127.0.0.1:{server.server_port} | {len(dash.data):,} public sample rows",flush=True)
        try:server.serve_forever()
        except KeyboardInterrupt:pass

if __name__=="__main__":
    main()
