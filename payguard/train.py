"""Train the anomaly model on simulated traffic (no labels used) and save it.

    python -m payguard.train --out models/iforest.joblib
    export PAYGUARD_MODEL=models/iforest.joblib
    export PAYGUARD_MODEL_SHA256=<hash printed below>
"""
import argparse

import numpy as np

from .dataset import CALIB_DAY, SIM_LARGE, collect_features, split_time
from .ml import AnomalyModel
from .simulator import generate


def train_and_save(out: str, seed: int = 1) -> str:
    """Train on simulated traffic (no labels), save, and return the file's SHA-256."""
    events, labels = generate(seed=seed, **SIM_LARGE)
    X, _, _, ts, _ = collect_features(events, labels)         # labels are NOT used for training
    early = np.array([t < split_time(CALIB_DAY) for t in ts])
    model = AnomalyModel.fit(X[early], seed=seed, X_calib=X[~early])
    print(f"Trained on {int(early.sum())} unlabelled transactions, calibrated on {int((~early).sum())} later ones -> {out}")
    return model.save(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="models/iforest.joblib")
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    print(f"PAYGUARD_MODEL_SHA256={train_and_save(args.out, args.seed)}")


if __name__ == "__main__":
    main()
