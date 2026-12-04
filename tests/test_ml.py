from datetime import datetime, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient

from payguard.api import create_app
from payguard.auth import create_api_key
from payguard.config import Config
from payguard.dataset import collect_features
from payguard.engine import Engine, ml_weight
from payguard.features import FEATURE_NAMES, extract
from payguard.ml import AnomalyModel, file_sha256
from payguard.models import Decision, Transaction, TxType
from payguard.simulator import generate
from payguard.state import AccountState

T0 = datetime(2026, 10, 15, 12, 0)


@pytest.fixture(scope="module")
def model():
    events, labels = generate(n_accounts=150, days=14, seed=3)
    X, _, _, ts, _ = collect_features(events, labels)
    return AnomalyModel.fit(X, seed=0)


def tx(i, acct, recipient, amount, ts, kind=TxType.transfer):
    return Transaction(tx_id=i, account_id=acct, recipient_id=recipient, tx_type=kind, amount=amount, timestamp=ts)


# ------------------------------------------------------------------ features and weights
def test_feature_vector_matches_names():
    x = extract(tx("t", "a", "b", 100.0, T0), AccountState(), None, Config())
    assert len(x) == len(FEATURE_NAMES)
    assert all(np.isfinite(x))


def test_ml_weight_is_bounded_monotonic_and_cannot_hold_alone():
    cfg = Config()
    risks = np.linspace(0, 1, 101)
    w = [ml_weight(r, cfg) for r in risks]
    assert w[0] == 0.0 and ml_weight(cfg.ml_floor, cfg) == 0.0
    assert all(b >= a for a, b in zip(w, w[1:]))
    assert max(w) == pytest.approx(cfg.ml_max_weight)
    assert cfg.ml_max_weight < cfg.hold_threshold          # the model can ask for step-up, never block


# ------------------------------------------------------------------ model behaviour and persistence
def test_risk_is_a_percentile_between_zero_and_one(model):
    r = model.risk_many(np.zeros((3, len(FEATURE_NAMES))))
    assert ((0 <= r) & (r <= 1)).all()


def test_recent_window_calibration_changes_the_percentile_map():
    events, labels = generate(n_accounts=100, days=14, seed=4)
    X, _, _, _, _ = collect_features(events, labels)
    plain = AnomalyModel.fit(X[:2000], seed=0)
    # If recent traffic has drifted to look more unusual to the forest, the same transaction should rank as
    # LESS extreme against that recent window than against the training window.
    drifted = X[2000:] + 3 * X.std(axis=0)
    recal = AnomalyModel.fit(X[:2000], seed=0, X_calib=drifted)
    sample = X[:300]
    assert recal.risk_many(sample).mean() < plain.risk_many(sample).mean()


def test_explanation_is_plain_language_and_skips_time_of_day(model):
    x = np.array(extract(tx("t", "a", "b", 100.0, T0), AccountState(), None, Config()))
    x[FEATURE_NAMES.index("tx_count_last_10min")] = 40
    text = model.explain(x, 0.999)
    assert "Unusual compared with normal traffic" in text
    assert "transactions in the last 10 minutes" in text
    assert "time of day" not in text


def test_save_load_roundtrip_and_hash_pinning(model, tmp_path):
    path = tmp_path / "m.joblib"
    digest = model.save(path)
    assert digest == file_sha256(path)
    loaded = AnomalyModel.load(path, expected_sha256=digest)
    X = np.random.default_rng(0).normal(size=(5, len(FEATURE_NAMES)))
    assert np.allclose(model.risk_many(X), loaded.risk_many(X))
    with pytest.raises(ValueError, match="hash"):
        AnomalyModel.load(path, expected_sha256="0" * 64)


def test_model_with_different_features_is_rejected(model, tmp_path):
    bad = AnomalyModel(model.forest, model.train_anomaly_sorted, model.mean, model.std, ["something_else"])
    bad.save(tmp_path / "bad.joblib")
    with pytest.raises(ValueError, match="feature"):
        AnomalyModel.load(tmp_path / "bad.joblib")


# ------------------------------------------------------------------ engine integration
def fanout(engine, acct="victim", n=14):
    out = []
    for i in range(5):                                   # ordinary history first
        out.append(engine.score(tx(f"h{i}", acct, "friend", 100.0, T0 - timedelta(days=2, minutes=i * 40))))
    for i in range(n):                                   # then a burst of ordinary-sized payments to new people
        out.append(engine.score(tx(f"f{i}", acct, f"stranger{i}", 120.0, T0 + timedelta(minutes=i))))
    return out


def test_engine_without_model_is_unchanged_and_has_no_ml_risk():
    res = fanout(Engine())
    assert all(r.ml_risk is None for r in res)
    assert all("ML_ANOMALY" not in {h.rule for h in r.reasons} for r in res)


def test_engine_with_model_flags_unusual_burst_but_never_holds_on_ml_alone(model):
    res = fanout(Engine(anomaly_model=model))
    flagged = [r for r in res if any(h.rule == "ML_ANOMALY" for h in r.reasons)]
    assert flagged, "an obvious burst of payments to new recipients should look unusual to the model"
    assert all(r.ml_risk is not None and r.ml_risk >= 0.95 for r in flagged)
    ml_only = [r for r in res if {h.rule for h in r.reasons} == {"ML_ANOMALY"}]
    assert all(r.decision != Decision.hold for r in ml_only)
    assert all(r.decision == Decision.step_up for r in ml_only if r.score >= 0.4)


def test_normal_history_is_not_flagged_by_the_model(model):
    res = fanout(Engine(anomaly_model=model))[:5]
    assert all(r.decision == Decision.allow for r in res)


# ------------------------------------------------------------------ API integration
def test_api_returns_ml_risk_and_rejects_tampered_model_file(model, tmp_path, monkeypatch):
    app = create_app(database_url="sqlite://", rate_limit_per_min=1000, anomaly_model=model)
    with TestClient(app) as client:
        with app.state.session_factory() as db:
            _, key = create_api_key(db, "provider-key", "provider", actor="test")
            db.commit()
        r = client.post("/transactions/score", headers={"X-API-Key": key}, json={
            "tx_id": "m1", "account_id": "alice", "recipient_id": "bob", "tx_type": "transfer",
            "amount": 100, "timestamp": "2026-10-10T10:00:00Z"})
        assert r.status_code == 200 and r.json()["ml_risk"] is not None

    path = tmp_path / "m.joblib"
    model.save(path)
    monkeypatch.setenv("PAYGUARD_MODEL_SHA256", "f" * 64)
    with pytest.raises(ValueError, match="hash"):
        create_app(database_url="sqlite://", model_path=str(path))
