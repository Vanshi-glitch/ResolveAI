"""Leakage-safe, creation-time late-resolution classification."""
import argparse
import hashlib
import json
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (average_precision_score, brier_score_loss,
    confusion_matrix, f1_score, precision_score, recall_score, roc_auc_score)
from sklearn.preprocessing import OneHotEncoder

from .data import DATA, ROOT

SLA_HOURS = 72
SLA = pd.Timedelta(hours=SLA_HOURS)
TZ = "America/New_York"
OBSERVED_UNTIL = pd.Timestamp("2026-06-01", tz=TZ)
VAL_START = pd.Timestamp("2025-10-13", tz=TZ)
TEST_START = pd.Timestamp("2025-11-03", tz=TZ)
CATEGORY = ["agency", "complaint_type", "borough", "open_data_channel_type"]
FEATURES = CATEGORY + ["weekday", "hour_band"]
LABEL = "late"
TITLES = {"agency": "Agency", "complaint_type": "Request type",
          "borough": "Borough", "open_data_channel_type": "Channel",
          "weekday": "Weekday", "hour_band": "Time opened"}

def parse_times(s):
    return pd.to_datetime(s, format="mixed", errors="coerce").dt.tz_localize(TZ, ambiguous="NaT", nonexistent="NaT")

def load(path=DATA):
    df = pd.read_csv(path, keep_default_na=False)
    dates = parse_times(df["created_date"])
    closes = parse_times(df["closed_date"])
    malformed = df["closed_date"].ne("") & closes.isna()
    valid = dates.notna() & ~malformed & (closes.isna() | (closes >= dates))
    ready = valid & (dates + SLA <= OBSERVED_UNTIL)
    df = df.loc[ready, CATEGORY].copy()
    for col in CATEGORY:
        df[col] = df[col].astype(str).str.strip().replace("", "Unknown")
    df["created"] = dates[ready]
    df["closed"] = closes[ready]
    df["due"] = df.created + SLA
    df[LABEL] = (df.closed.isna() | (df.closed > df.due)).astype(int)
    df.index = np.arange(1, len(df)+1)
    return df.sort_values("created"), {"loaded": len(dates), "excluded": int((~ready).sum())}

def creation_features(df):
    local = df.created.dt.tz_convert(TZ)
    frame = df[CATEGORY].copy()
    frame["weekday"] = local.dt.day_name()
    frame["hour_band"] = local.dt.hour.map(lambda h: ["00:00–05:59", "06:00–11:59", "12:00–17:59", "18:00–23:59"][h//6])
    return frame[FEATURES]

def time_split(df):
    ft = df[df.due < VAL_START]
    va = df[(df.created >= VAL_START) & (df.due < TEST_START)]
    te = df[df.created >= TEST_START]
    if not all(len(d) and d.late.nunique() == 2 for d in (ft, va, te)):
        raise ValueError("Need both outcomes in each temporal cohort")
    assert ft.due.max() < va.created.min() and va.due.max() < te.created.min()
    return ft, va, te

def choose_threshold(y, probabilities):
    # Use validation only. Resolve equal F1 toward higher threshold.
    grid = np.linspace(.1, .9, 81).round(2)
    return float(max(grid, key=lambda q: (f1_score(y, probabilities >= q, zero_division=0), q)))

def evaluate(y, p, threshold):
    pred = p >= threshold
    def rnd(x): return round(float(x), 4)
    return dict(
        roc_auc=rnd(roc_auc_score(y,p)), pr_auc_ap=rnd(average_precision_score(y,p)),
        brier=rnd(brier_score_loss(y,p)), precision=rnd(precision_score(y,pred,zero_division=0)),
        recall=rnd(recall_score(y,pred,zero_division=0)), f1=rnd(f1_score(y,pred,zero_division=0)),
        confusion_matrix=confusion_matrix(y,pred,labels=[0,1]).tolist(),
    )

@dataclass
class Run:
    encoder: ColumnTransformer
    classifier: LogisticRegression
    cohort: pd.DataFrame
    test: pd.DataFrame
    options: dict
    report: dict

    def risks(self, df):
        return self.classifier.predict_proba(self.encoder.transform(creation_features(df)))[:,1]

    def explanation(self, row):
        x = creation_features(row)
        vec = self.encoder.transform(x)
        if hasattr(vec, "tocoo"):
            idx = vec.tocoo().col
        else:
            idx = np.flatnonzero(vec[0])
        enc = self.encoder.named_transformers_["category"]
        widths = [len(cats) - max(0,len(group)-1) if group is not None else len(cats)
                  for cats,group in zip(enc.categories_,enc.infrequent_categories_)]
        factors = []
        cumulative = 0
        for column, width in zip(FEATURES, widths):
            contribution = sum(float(self.classifier.coef_[0,i]) for i in idx if cumulative <= i < cumulative+width)
            factors.append({"feature": TITLES[column], "value": str(x.iloc[0][column]),
                            "log_odds_delta": round(contribution,5)})
            cumulative += width
        assert cumulative == len(self.classifier.coef_[0])
        return dict(risk=round(float(self.risks(row)[0]),6), intercept=round(float(self.classifier.intercept_[0]),5),
                    factors=sorted(factors,key=lambda e:abs(e["log_odds_delta"]),reverse=True))

def train(path=DATA):
    df, counts = load(path)
    ft, va, te = time_split(df)
    xft, xva, xte = [creation_features(x) for x in (ft,va,te)]
    encoder = ColumnTransformer([("category",OneHotEncoder(handle_unknown="ignore", min_frequency=15),FEATURES)])
    zft = encoder.fit_transform(xft)
    model = LogisticRegression(C=1.0, max_iter=1000, random_state=12).fit(zft, ft.late)
    dummy = DummyClassifier(strategy="prior").fit(xft,ft.late)
    pva = model.predict_proba(encoder.transform(xva))[:,1]
    pte = model.predict_proba(encoder.transform(xte))[:,1]
    threshold = choose_threshold(va.late, pva)
    d_threshold = choose_threshold(va.late, dummy.predict_proba(xva)[:,1])
    def summary(d):
        return dict(n=len(d), late_rate=round(float(d.late.mean()),4), earliest=str(d.created.min()), latest=str(d.created.max()))
    report = {"available_at": "ticket creation, using recorded fields as proxy",
              "source": "NYC Open Data 311 | weekly sampled historical snapshot",
              "snapshot_sha256":hashlib.sha256(Path(path).read_bytes()).hexdigest(),
              "sklearn": sklearn.__version__, "demo_sla_hours":SLA_HOURS,
              "label_cutoff":str(OBSERVED_UNTIL),
              "counts":counts,"cohorts":dict(train=summary(ft),validation=summary(va),test=summary(te)),
              "validation_f1_threshold":threshold,"baseline_validation_f1_threshold":d_threshold,
              "test_metrics":dict(logistic=evaluate(te.late,pte,threshold),
                                  prevalence_baseline=evaluate(te.late,dummy.predict_proba(xte)[:,1],d_threshold))}
    options = {k:sorted(ft[k].unique().tolist()) for k in CATEGORY}
    return Run(encoder,model,df,te,options,report)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data",type=Path,default=DATA)
    parser.add_argument("--output",type=Path,default=ROOT/"docs"/"metrics.json")
    opts=parser.parse_args()
    report=train(opts.data).report
    opts.output.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))
