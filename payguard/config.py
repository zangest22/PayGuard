from dataclasses import dataclass


@dataclass
class Config:
    # Decision thresholds on the 0..1 risk score.
    step_up_threshold: float = 0.40   # ask for extra confirmation
    hold_threshold: float = 0.70      # hold the transaction briefly

    # Used until an account has enough history to know its "typical" amount (ZMW).
    default_typical_amount: float = 150.0
    min_history_for_profile: int = 3

    # Rule parameters.
    sim_swap_strong_hours: int = 24
    sim_swap_weak_hours: int = 72
    large_cashout_min: float = 500.0
    rapid_cashout_window_min: int = 10
    rapid_cashout_count: int = 3
    cashout_value_window_min: int = 60
    cashout_value_min: float = 1000.0
    cashout_value_multiple: float = 5.0
    new_recipient_multiple: float = 3.0
    new_recipient_min_amount: float = 300.0
    anomaly_multiple: float = 5.0
    anomaly_min_amount: float = 1000.0
    mule_window_min: int = 30
    mule_distinct_senders: int = 4     # other senders already seen when this one arrives
    reversal_window_min: int = 30
    reversal_fraction: float = 0.8

    # ML layer. Chosen up front, not tuned on test data: the model alone asks for step-up when a
    # transaction is in the top ~1% most unusual seen in training, and can never hold on its own.
    ml_floor: float = 0.95
    ml_full: float = 0.99
    ml_max_weight: float = 0.40

    # Zambia is UTC+2; used for the "odd hour" rule.
    local_utc_offset_hours: int = 2
