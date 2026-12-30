import csv
import io
import json
import math
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from resolveai.app import Dashboard, handler
from resolveai.model import CATEGORY, FEATURES, creation_features, time_split, train

class ResolveAI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run_model = train()
        cls.dashboard = Dashboard(cls.run_model)
        cls.server = ThreadingHTTPServer(("127.0.0.1",0),handler(cls.dashboard))
        cls.worker = threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.worker.start()
        cls.base=f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.worker.join()
        cls.server.server_close()

    def get(self,path):
        with urlopen(self.base+path,timeout=8) as r:return json.load(r)

    def post(self,body,content_type="application/json"):
        req=Request(self.base+"/api/predict",data=json.dumps(body).encode(),headers={"Content-Type":content_type})
        with urlopen(req,timeout=8) as r:return json.load(r)

    def example(self):
        return {**{k:self.run_model.options[k][0] for k in CATEGORY},"created":"2025-11-20T12:00"}

    def test_bundled_inputs_and_feature_whitelist(self):
        self.assertEqual(self.run_model.report["counts"]["loaded"],14400)
        self.assertEqual(list(creation_features(self.run_model.cohort).columns),FEATURES)
        self.assertTrue({"closed","due","late","status","unique_key","incident_address"}.isdisjoint(FEATURES))
        changed=self.run_model.cohort.copy()
        changed["closed"]=changed.closed.max()
        changed["due"]=changed.due.min()
        changed["late"]=1-changed.late
        self.assertTrue((self.run_model.risks(changed)==self.run_model.risks(self.run_model.cohort)).all())

    def test_chronological_split_separates_mature_labels(self):
        a,b,c=time_split(self.run_model.cohort)
        self.assertLess(a.due.max(),b.created.min())
        self.assertLess(b.due.max(),c.created.min())
        self.assertTrue(set(a.index).isdisjoint(c.index))
        self.assertEqual(len(c),2700)

    def test_metrics_are_finite_with_matching_confusion_counts(self):
        report=self.get("/api/metrics")
        for m in report["test_metrics"].values():
            self.assertEqual(sum(map(sum,m["confusion_matrix"])),report["cohorts"]["test"]["n"])
            self.assertTrue(all(math.isfinite(v) for k,v in m.items() if k!="confusion_matrix"))
        self.assertGreater(report["test_metrics"]["logistic"]["pr_auc_ap"],report["test_metrics"]["prevalence_baseline"]["pr_auc_ap"])

    def test_dashboard_and_exports(self):
        with urlopen(self.base+"/",timeout=8) as r:
            self.assertIn(b"Priority queue",r.read())
        self.assertEqual(self.get("/healthz"),{"status":"ok"})
        d=self.get("/api/dashboard")
        previous=self.get("/api/dashboard?week="+d["weeks"][0])
        self.assertNotEqual(d["week"],previous["week"])
        self.assertGreater(d["cards"]["open_at_replay"],0)
        self.assertTrue(d["queues_by_state"]["Watch"])
        self.assertTrue(all(r["queue_state"]=="Watch" for r in d["queues_by_state"]["Watch"]))
        with urlopen(self.base+"/api/queue.csv?state=Watch",timeout=8) as r:
            self.assertEqual(r.headers.get_content_type(),"text/csv")
            exported=list(csv.DictReader(io.StringIO(r.read().decode())))
            self.assertEqual(len(exported),len(d["queues_by_state"]["Watch"]))
            self.assertEqual(exported[0]["queue_state"],"Watch")

    def test_explanation_is_additive_and_finite(self):
        d=self.get("/api/dashboard")
        e=self.get("/api/explain?id="+str(d["queue"][0]["id"]))
        reconstructed=1/(1+math.exp(-(e["intercept"]+sum(f["log_odds_delta"] for f in e["factors"]))))
        self.assertAlmostEqual(reconstructed,e["risk"],places=4)
        self.assertEqual(len(e["factors"]),len(FEATURES))

    def test_predict_validation(self):
        self.assertIn(self.post(self.example())["priority"],{"Routine","Watch"})
        self.assertIn("agency",self.post({**self.example(),"agency":"Unseen type"})["unknown_categories"])
        for wrong in ({**self.example(),"closed":"2025-11-20T12:00"},
                      {**self.example(),"created":"2025-11-02T01:30"},
                      {**self.example(),"created":"yesterday"}):
            with self.assertRaises(HTTPError) as ctx:self.post(wrong)
            self.assertEqual(ctx.exception.code,400)
        with self.assertRaises(HTTPError) as ctx:self.post(self.example(),"text/plain")
        self.assertEqual(ctx.exception.code,415)

if __name__=="__main__":unittest.main()
