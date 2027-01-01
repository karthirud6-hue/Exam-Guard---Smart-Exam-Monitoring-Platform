"""
Train the gaze model from the recordings in training_data/.

    venv\\Scripts\\python train_gaze_model.py

1. Loads every recording (collect_gaze_data.py).
2. Tests three ways of deciding "on screen / away" honestly:
     - rules:   the current hand-set thresholds (no training),
     - logreg:  logistic regression,
     - mlp:     a small neural network (32 -> 16 neurons).
   With 2+ people, each person is tested by a model trained only on the
   others (so the score is for a NEW student). With one person, each round is
   tested by a model trained on the other round.
3. Keeps whichever is best at the thing that matters for warnings: few false
   alarms (student looking at the screen flagged as away) and few misses.
4. Retrains it on all data and saves models/gaze_model.json (plain numbers;
   the server needs only numpy) plus a report, models/gaze_model_report.txt.

The server picks the new model up when it next starts.
"""

import csv
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np

from gaze_model import EYE_SCORES, FEATURE_NAMES, LABELS, RAW_KEYS, GazeModel, feature_vector, rules_label

BACKEND_DIR = Path(__file__).resolve().parent
DATA_DIR = BACKEND_DIR / "training_data"
MODEL_PATH = BACKEND_DIR / "models" / "gaze_model.json"
REPORT_PATH = BACKEND_DIR / "models" / "gaze_model_report.txt"

MIN_CONFIDENCE = 0.6


# ---------------------------------------------------------------- data

def load_recordings(data_dir=DATA_DIR):
    rows = []
    for path in sorted(Path(data_dir).glob("*.csv")):
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("label") not in LABELS:
                    continue
                features = {k: float(r[k]) for k in RAW_KEYS}
                baseline = {k: float(r["b_" + k]) for k in RAW_KEYS}
                rows.append({
                    "person": r["person"],
                    "session": r["person"] + "/" + r["session"],
                    "round": max(1, int(r["round"])),   # calibration frames join round 1
                    "label": r["label"],
                    "features": features,
                    "baseline": baseline,
                })
    return rows


def matrices(rows):
    X = np.array([feature_vector(r["features"], r["baseline"]) for r in rows])
    y = np.array([r["label"] for r in rows])
    return X, y


def split_groups(rows):
    """(name, groups) for the most honest split the data allows."""
    persons = {r["person"] for r in rows}
    sessions = {r["session"] for r in rows}
    if len(persons) >= 2:
        return "leave-one-person-out (score for a new student)", np.array([r["person"] for r in rows])
    if len(sessions) >= 2:
        return "leave-one-session-out (one person only: optimistic)", np.array([r["session"] for r in rows])
    return "leave-one-round-out (one recording only: optimistic)", np.array([r["round"] for r in rows])


# ---------------------------------------------------------------- models

def make_model(kind):
    from sklearn.linear_model import LogisticRegression
    from sklearn.neural_network import MLPClassifier
    if kind == "logreg":
        return LogisticRegression(max_iter=3000, C=1.0, class_weight="balanced")
    if kind == "mlp":
        return MLPClassifier(hidden_layer_sizes=(32, 16), alpha=1e-3, max_iter=2000,
                             random_state=0)
    raise ValueError(kind)


def fit(kind, X, y):
    mean = X.mean(axis=0)
    scale = X.std(axis=0)
    scale[scale < 1e-9] = 1.0
    model = make_model(kind)
    model.fit((X - mean) / scale, y)
    return export(kind, model, mean, scale)


def export(kind, model, mean, scale):
    if kind == "logreg":
        layers = [{"W": model.coef_.T.tolist(), "b": model.intercept_.tolist()}]
    else:
        layers = [{"W": W.tolist(), "b": b.tolist()}
                  for W, b in zip(model.coefs_, model.intercepts_)]
    return {
        "version": 1,
        "kind": kind,
        "features": list(FEATURE_NAMES),
        "classes": [str(c) for c in model.classes_],
        "mean": mean.tolist(),
        "scale": scale.tolist(),
        "layers": layers,
        "min_confidence": MIN_CONFIDENCE,
    }


def predict_all(kind, data, rows, X):
    if kind == "rules":
        return np.array([rules_label(r["features"], r["baseline"]) for r in rows])
    model = GazeModel(data)
    return np.array([model.predict(r["features"], r["baseline"])[0] for r in rows])


# ---------------------------------------------------------------- scoring

def score(y_true, y_pred):
    away_true = y_true != "screen"
    away_pred = y_pred != "screen"
    screen_n = int((~away_true).sum())
    away_n = int(away_true.sum())
    false_alarm = float((away_pred & ~away_true).sum() / screen_n) if screen_n else 0.0
    missed = float((~away_pred & away_true).sum() / away_n) if away_n else 0.0
    # A correct "away" with the wrong direction still raises the right warning
    return {
        "accuracy": float((y_true == y_pred).mean()),
        "false_alarm_rate": false_alarm,
        "miss_rate": missed,
        "away_balanced_accuracy": 1.0 - (false_alarm + missed) / 2,
        "per_label_recall": {
            label: float((y_pred[y_true == label] == label).mean())
            for label in LABELS if (y_true == label).any()
        },
    }


def cross_validate(kind, rows, X, y, groups):
    predictions = np.empty(len(y), dtype=object)
    for g in np.unique(groups):
        test = groups == g
        train = ~test
        if kind == "rules":
            predictions[test] = predict_all("rules", None, [r for r, t in zip(rows, test) if t], None)
            continue
        if len(set(y[train])) < 2:
            predictions[test] = "screen"
            continue
        data = fit(kind, X[train], y[train])
        predictions[test] = predict_all(kind, data, [r for r, t in zip(rows, test) if t], X[test])
    return score(y, predictions.astype(str)), predictions.astype(str)


def confusion(y_true, y_pred):
    labels = [l for l in LABELS if l in set(y_true) | set(y_pred)]
    lines = ["true \\ predicted  " + " ".join(f"{l:>7}" for l in labels)]
    for t in labels:
        counts = [int(((y_true == t) & (y_pred == p)).sum()) for p in labels]
        lines.append(f"{t:>16}  " + " ".join(f"{c:>7}" for c in counts))
    return "\n".join(lines)


def pct(x):
    return f"{100 * x:5.1f}%"


# ---------------------------------------------------------------- main

def train(data_dir=DATA_DIR, model_path=MODEL_PATH, report_path=REPORT_PATH, quiet=False):
    rows = load_recordings(data_dir)
    if not rows:
        raise SystemExit(f"No recordings in {data_dir}. Run collect_gaze_data.py first.")
    labels = Counter(r["label"] for r in rows)
    if "screen" not in labels or len(labels) < 2:
        raise SystemExit("Need 'screen' frames and at least one 'away' label to train.")

    X, y = matrices(rows)
    split_name, groups = split_groups(rows)

    results = {}
    for kind in ("rules", "logreg", "mlp"):
        results[kind] = cross_validate(kind, rows, X, y, groups)

    trainable = ("logreg", "mlp")
    best = max(trainable, key=lambda k: (round(results[k][0]["away_balanced_accuracy"], 3),
                                         results[k][0]["accuracy"]))

    data = fit(best, X, y)
    data["trained_at"] = datetime.now().isoformat(timespec="seconds")
    data["trained_on"] = {
        "frames": len(rows),
        "people": len({r["person"] for r in rows}),
        "recordings": len({r["session"] for r in rows}),
        "labels": dict(labels),
    }
    data["validation"] = {"method": split_name, **results[best][0]}
    data["rules_validation"] = results["rules"][0]

    Path(model_path).parent.mkdir(parents=True, exist_ok=True)
    with open(model_path, "w", encoding="utf-8") as f:
        json.dump(data, f)

    lines = [
        "Exam Guard - trained gaze model report",
        f"Trained {data['trained_at']} on {len(rows)} frames, "
        f"{data['trained_on']['people']} people, {data['trained_on']['recordings']} recordings",
        f"Frames per label: {dict(labels)}",
        f"Validation: {split_name}",
        "",
        f"{'method':<8} {'accuracy':>9} {'false alarms':>13} {'missed away':>12} {'balanced':>9}",
    ]
    for kind in ("rules", "logreg", "mlp"):
        s = results[kind][0]
        mark = "  <- saved" if kind == best else ""
        lines.append(f"{kind:<8} {pct(s['accuracy']):>9} {pct(s['false_alarm_rate']):>13} "
                     f"{pct(s['miss_rate']):>12} {pct(s['away_balanced_accuracy']):>9}{mark}")
    lines += [
        "",
        "false alarms = looking at the screen but flagged as away (lower is better)",
        "missed away  = looking away but called 'on screen' (lower is better)",
        "",
        f"Per-label recall ({best}): " + ", ".join(
            f"{k} {pct(v).strip()}" for k, v in results[best][0]["per_label_recall"].items()),
        "",
        f"Confusion matrix ({best}, every frame tested by a model that did not see it):",
        confusion(y, results[best][1]),
    ]
    if data["trained_on"]["people"] < 2:
        lines += ["", "NOTE: recordings from only one person. Record 3-5 teammates for a "
                      "score that holds for new students."]
    report = "\n".join(lines)
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(report + "\n")
    if not quiet:
        print(report)
        print(f"\nSaved {model_path}\nRestart the backend to use it.")
    return data, results


if __name__ == "__main__":
    train(*(sys.argv[1:2] or []))
