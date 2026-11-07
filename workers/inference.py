"""Deterministic CPU predictor over synthetic feature vectors.

Each predictor version is a small fixed-weight MLP whose weights are derived from a
version-specific seed, so identical inputs always produce identical outputs and two
versions produce distinguishable outputs.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from app.config import get_settings

VERSION_SEEDS = {"v1": 1729, "v2": 4104}
NUM_CLASSES = 4


@dataclass(frozen=True)
class PredictionResult:
    label: int
    scores: list[float]
    version: str


class Predictor:
    def __init__(
        self,
        version: str = "v1",
        feature_dim: int = 16,
        hidden_dim: int = 256,
        depth: int = 4,
        num_classes: int = NUM_CLASSES,
    ) -> None:
        if version not in VERSION_SEEDS:
            raise ValueError(f"unknown predictor version {version!r}")
        rng = np.random.default_rng(VERSION_SEEDS[version])
        self.version = version
        self.feature_dim = feature_dim
        self.depth = depth
        self.w_in = rng.standard_normal((feature_dim, hidden_dim)) / np.sqrt(feature_dim)
        self.w_hidden = rng.standard_normal((hidden_dim, hidden_dim)) / np.sqrt(hidden_dim)
        self.w_out = rng.standard_normal((hidden_dim, num_classes)) / np.sqrt(hidden_dim)
        self.b_out = rng.standard_normal(num_classes) * 0.1

    def predict(self, features: Sequence[float]) -> PredictionResult:
        x = np.asarray(features, dtype=np.float64)
        h = np.tanh(x @ self.w_in)
        for _ in range(self.depth):
            h = np.tanh(h @ self.w_hidden)
        logits = h @ self.w_out + self.b_out
        exp = np.exp(logits - logits.max())
        probs = exp / exp.sum()
        return PredictionResult(
            label=int(np.argmax(probs)),
            scores=[round(float(p), 6) for p in probs],
            version=self.version,
        )


@lru_cache
def _cached_predictor(version: str, feature_dim: int, hidden_dim: int, depth: int) -> Predictor:
    return Predictor(version, feature_dim, hidden_dim, depth)


def get_predictor() -> Predictor:
    s = get_settings()
    return _cached_predictor(
        s.predictor_version, s.feature_dim, s.inference_hidden_dim, s.inference_depth
    )
