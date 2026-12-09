"""Look-through exposure aggregation for funds and pooled instruments."""
from __future__ import annotations

import math
from typing import Mapping, Sequence


def aggregate_lookthrough_exposures(
    weights: Mapping[str, float],
    lookthrough: Mapping[str, Mapping[str, Mapping[str, float]]],
    *,
    required_dimensions: Sequence[str] = (),
    max_exposure_by_dimension: Mapping[str, float] | None = None,
) -> Mapping[str, Mapping[str, float]]:
    """Aggregate fractional classifications through each asset into portfolio exposure.

    For each asset and dimension, category shares must sum to exactly one within
    tolerance. Missing required look-through data fails closed; no residual
    category or synthetic allocation is inferred.
    """
    if not isinstance(weights, Mapping) or not weights:
        raise ValueError("weights must be a non-empty mapping")
    assets = set(weights)
    if not isinstance(lookthrough, Mapping) or set(lookthrough) != assets:
        raise ValueError("look-through data must identify every and only portfolio asset")

    clean_weights: dict[str, float] = {}
    for asset, weight in weights.items():
        if (not isinstance(asset, str) or not asset.strip()
                or isinstance(weight, bool) or not isinstance(weight, (int, float))
                or not math.isfinite(float(weight)) or weight < 0):
            raise ValueError("asset identifiers and weights must be valid")
        clean_weights[asset] = float(weight)
    if not math.isclose(sum(clean_weights.values()), 1.0, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError("portfolio weights must sum to one")

    required = tuple(required_dimensions)
    if (len(set(required)) != len(required)
            or any(not isinstance(item, str) or not item.strip() for item in required)):
        raise ValueError("required dimensions must be unique non-empty strings")

    aggregate: dict[str, dict[str, float]] = {}
    for asset, dimensions in lookthrough.items():
        if not isinstance(dimensions, Mapping):
            raise ValueError(f"look-through dimensions for {asset} must be a mapping")
        if any(dimension not in dimensions for dimension in required):
            raise ValueError(f"asset {asset} is missing required look-through data")
        for dimension, shares in dimensions.items():
            if not isinstance(dimension, str) or not dimension.strip():
                raise ValueError("exposure dimension names must be non-empty strings")
            if not isinstance(shares, Mapping) or not shares:
                raise ValueError(f"look-through shares for {asset}/{dimension} must be non-empty")
            total_share = 0.0
            clean_shares: dict[str, float] = {}
            for category, share in shares.items():
                if not isinstance(category, str) or not category.strip():
                    raise ValueError("look-through categories must be non-empty strings")
                if (isinstance(share, bool) or not isinstance(share, (int, float))
                        or not math.isfinite(float(share)) or not 0 <= share <= 1):
                    raise ValueError("look-through shares must be finite values in [0, 1]")
                clean_shares[category] = float(share)
                total_share += float(share)
            if not math.isclose(total_share, 1.0, rel_tol=1e-9, abs_tol=1e-9):
                raise ValueError(f"look-through shares must sum to one for {asset}/{dimension}")
            buckets = aggregate.setdefault(dimension, {})
            for category, share in clean_shares.items():
                buckets[category] = buckets.get(category, 0.0) + clean_weights[asset] * share

    for dimension in required:
        if dimension not in aggregate:
            raise ValueError(f"required look-through dimension is absent: {dimension}")

    limits = max_exposure_by_dimension or {}
    if not isinstance(limits, Mapping):
        raise ValueError("exposure limits must be a mapping")
    for dimension, limit in limits.items():
        if (dimension not in aggregate or isinstance(limit, bool)
                or not isinstance(limit, (int, float))
                or not math.isfinite(float(limit)) or not 0 < limit <= 1):
            raise ValueError(f"invalid concentration limit for dimension {dimension}")
        if any(value > float(limit) + 1e-12 for value in aggregate[dimension].values()):
            raise ValueError(f"look-through concentration limit breached: {dimension}")

    return {
        dimension: dict(sorted(buckets.items()))
        for dimension, buckets in sorted(aggregate.items())
    }
