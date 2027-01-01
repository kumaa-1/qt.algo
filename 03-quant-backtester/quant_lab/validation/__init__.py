"""Statistical validation, data split guards, and robustness modules."""

from quant_lab.validation.baseline_lift import (
    BaselineLiftResult,
    evaluate_random_entry_baseline_lift,
)
from quant_lab.validation.overfitting import (
    CSCVPBOResult,
    combinatorial_purged_cv_pbo,
    effective_num_trials,
    min_track_record_length,
    probabilistic_sharpe_ratio,
    romano_wolf_stepdown,
)
from quant_lab.validation.prop_simulator import prop_config_preset

__all__ = [
    "BaselineLiftResult",
    "CSCVPBOResult",
    "combinatorial_purged_cv_pbo",
    "effective_num_trials",
    "evaluate_random_entry_baseline_lift",
    "min_track_record_length",
    "probabilistic_sharpe_ratio",
    "prop_config_preset",
    "romano_wolf_stepdown",
]
