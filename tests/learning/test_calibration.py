import numpy as np
import pytest

from app.learning.calibration import evaluate_calibration, reliability
from app.learning.feedback import VerifiedField, group_split
from scripts.reading_benchmark.agent_metrics import transcription


def test_calibration_uses_reviewed_groups_and_never_deploys():
    rows = [VerifiedField("one", f"group-{i}", "ppocrv5_mobile", (.2, .7)[i % 2],
                          bool(i % 2), True) for i in range(160)]
    assert evaluate_calibration([])["status"] == "insufficient_data"
    assert evaluate_calibration(rows, min_groups=4)["status"] == "offline_only"
    result = evaluate_calibration(rows, min_groups=4)
    assert set(result["validation"]) == {"logistic", "isotonic"}
    assert result["held_out"]["brier"] == 0.
    assert result["held_out"]["ece"] == 0.
    assert group_split("one", "group-2") == rows[2].split
    assert evaluate_calibration(rows * 3, min_groups=4)["groups"] == result["groups"]
    with pytest.raises(ValueError):
        evaluate_calibration([*rows, VerifiedField("other", "g", "ppocrv5_mobile", .5, True, True)])
    with pytest.raises(ValueError):
        group_split("one", "")


def test_quality_metrics_need_independent_references():
    assert transcription(None, "sample")["wer"] is None
    assert transcription("AB CD", "AB CE") == {"cer": .2, "wer": .5, "exact": False}
    stats = reliability(np.array([.2, 1]), np.array([0, 1]))
    assert stats["brier"] == pytest.approx(.02)
    assert stats["ece"] == pytest.approx(.1)
    assert reliability(np.array([]), np.array([]))["brier"] is None
    with pytest.raises(ValueError):
        reliability(np.array([1.2]), np.array([1]))
