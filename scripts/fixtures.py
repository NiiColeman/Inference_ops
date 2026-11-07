"""Deterministic synthetic request generation shared by workload tooling and tests."""

import random
from dataclasses import dataclass

INVALID_KINDS = ("empty", "short", "long")


@dataclass(frozen=True)
class SyntheticRequest:
    index: int
    request_id: str
    kind: str
    features: list[float]


def make_features(rng: random.Random, dim: int) -> list[float]:
    return [round(rng.gauss(0.0, 1.0), 6) for _ in range(dim)]


def generate_requests(
    count: int,
    seed: int = 42,
    dim: int = 16,
    invalid_ratio: float = 0.0,
    label: str = "run",
) -> list[SyntheticRequest]:
    rng = random.Random(seed)
    requests = []
    for i in range(count):
        kind = "valid"
        if invalid_ratio > 0 and rng.random() < invalid_ratio:
            kind = INVALID_KINDS[rng.randrange(len(INVALID_KINDS))]
        if kind == "empty":
            features: list[float] = []
        elif kind == "short":
            features = make_features(rng, max(1, dim // 2))
        elif kind == "long":
            features = make_features(rng, dim * 2)
        else:
            features = make_features(rng, dim)
        requests.append(SyntheticRequest(i, f"{label}-{seed}-{i:05d}", kind, features))
    return requests
