import pytest

from scripts.fixtures import generate_requests
from workers.inference import NUM_CLASSES, Predictor


@pytest.fixture(scope="module")
def features() -> list[float]:
    return generate_requests(1, seed=7)[0].features


def test_predictions_are_deterministic(features):
    a = Predictor("v1").predict(features)
    b = Predictor("v1").predict(features)
    assert a == b


def test_scores_form_a_distribution(features):
    result = Predictor("v1").predict(features)
    assert len(result.scores) == NUM_CLASSES
    assert 0 <= result.label < NUM_CLASSES
    assert sum(result.scores) == pytest.approx(1.0, abs=1e-5)
    assert result.scores[result.label] == max(result.scores)


def test_versions_are_distinguishable():
    requests = generate_requests(50, seed=3)
    v1, v2 = Predictor("v1"), Predictor("v2")
    outputs_v1 = [v1.predict(r.features).scores for r in requests]
    outputs_v2 = [v2.predict(r.features).scores for r in requests]
    assert outputs_v1 != outputs_v2
    assert v1.predict(requests[0].features).version == "v1"
    assert v2.predict(requests[0].features).version == "v2"


def test_unknown_version_rejected():
    with pytest.raises(ValueError):
        Predictor("v9")


def test_workload_generation_is_reproducible():
    a = generate_requests(20, seed=11, invalid_ratio=0.3)
    b = generate_requests(20, seed=11, invalid_ratio=0.3)
    assert a == b
    assert all(len(r.features) == 16 for r in generate_requests(20, seed=11))
