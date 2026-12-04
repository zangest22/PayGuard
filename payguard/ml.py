"""Unsupervised anomaly model (isolation forest) with percentile risk and plain-language explanations.

The model never sees fraud labels. It learns what normal traffic looks like and scores how unusual a
transaction is, so it can react to patterns nobody wrote a rule for.

SECURITY: model files are Python pickles (via joblib). Loading a pickle from an untrusted source can run
arbitrary code. Only load model files you trained yourself, and pin the file's SHA-256 with
PAYGUARD_MODEL_SHA256 so a swapped file is rejected before it is loaded.
"""
import hashlib
from pathlib import Path
from typing import Optional

import joblib
import numpy as np
from sklearn.ensemble import IsolationForest

from .features import FEATURE_NAMES, label


_NOT_EXPLANATORY = {"hour_sin", "hour_cos", "is_cash_out", "is_transfer", "log_amount"}


def file_sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class AnomalyModel:
    def __init__(self, forest, train_anomaly_sorted, mean, std, feature_names):
        self.forest = forest
        self.train_anomaly_sorted = train_anomaly_sorted   # for converting a raw score to a percentile
        self.mean, self.std = mean, std
        self.feature_names = list(feature_names)

    @classmethod
    def fit(cls, X, seed: int = 0, n_estimators: int = 200, X_calib=None) -> "AnomalyModel":
        """Train on X (unlabelled). If X_calib is given (a more recent window of ordinary traffic), the
        percentile map is built from it instead, so "top 1% unusual" means top 1% of RECENT traffic.
        This keeps the alert rate stable when traffic drifts after training."""
        X = np.asarray(X, dtype=float)
        forest = IsolationForest(n_estimators=n_estimators, random_state=seed).fit(X)
        ref = X if X_calib is None else np.asarray(X_calib, dtype=float)
        ref_scores = np.sort(-forest.score_samples(ref))
        return cls(forest, ref_scores, X.mean(axis=0), X.std(axis=0) + 1e-9, FEATURE_NAMES)

    # ---- scoring
    def anomaly(self, X) -> np.ndarray:
        return -self.forest.score_samples(np.asarray(X, dtype=float))

    def risk_many(self, X) -> np.ndarray:
        """Percentile (0..1): the share of training transactions that looked LESS unusual than this one."""
        return np.searchsorted(self.train_anomaly_sorted, self.anomaly(X), side="right") / len(self.train_anomaly_sorted)

    def risk(self, x) -> float:
        return float(self.risk_many([x])[0])

    def explain(self, x, risk: Optional[float] = None) -> str:
        z = (np.asarray(x, dtype=float) - self.mean) / self.std
        for j, name in enumerate(self.feature_names):          # these describe the kind of transaction, not why it is odd
            if name in _NOT_EXPLANATORY:
                z[j] = 0.0
        i = int(np.argmax(np.abs(z)))
        r = self.risk(x) if risk is None else risk
        direction = "unusually high" if z[i] > 0 else "unusually low"
        return (f"Unusual compared with normal traffic (more unusual than {r:.1%} of recent normal traffic); "
                f"most notable: {label(self.feature_names[i])} is {direction}")

    # ---- persistence
    def save(self, path) -> str:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)
        return file_sha256(path)

    @staticmethod
    def load(path, expected_sha256: Optional[str] = None) -> "AnomalyModel":
        if expected_sha256 and file_sha256(path) != expected_sha256.lower():
            raise ValueError("Model file hash does not match PAYGUARD_MODEL_SHA256; refusing to load it")
        model = joblib.load(path)
        if not isinstance(model, AnomalyModel):
            raise ValueError("File does not contain an AnomalyModel")
        if model.feature_names != FEATURE_NAMES:
            raise ValueError("Model was trained with a different feature set; retrain it")
        return model
