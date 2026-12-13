"""Small deterministic histogram gradient boosted regressor, no new runtime dependencies."""
from bisect import bisect_left
from math import isfinite
from statistics import fmean

ROUNDS, BINS, DEPTH, MIN_LEAF = 32, 16, 2, 24
RATE, PENALTY = 0.08, 10


def _tree(columns, errors, ids, depth):
    total = sum(errors[i] for i in ids)
    n = len(ids)
    best, split = 0.0, None
    if depth and n >= 2 * MIN_LEAF:
        for name, (bounds, bins) in columns.items():
            counts, sums = [0] * (len(bounds) + 1), [0.0] * (len(bounds) + 1)
            for i in ids:
                k = bins[i]
                counts[k] += 1
                sums[k] += errors[i]
            left, subtotal = 0, 0.0
            for j, limit in enumerate(bounds):
                left += counts[j]
                subtotal += sums[j]
                right = n - left
                if min(left, right) < MIN_LEAF:
                    continue
                gain = (subtotal ** 2 / (left + PENALTY) + (total - subtotal) ** 2 / (right + PENALTY)
                        - total ** 2 / (n + PENALTY))
                if gain > best:
                    best, split = gain, (name, limit, j)
    if split is None:
        return RATE * total / (n + PENALTY)
    name, limit, j = split
    bins = columns[name][1]
    left_ids, right_ids = [], []
    for i in ids:
        (left_ids if bins[i] <= j else right_ids).append(i)
    return [name, limit, _tree(columns, errors, left_ids, depth - 1),
            _tree(columns, errors, right_ids, depth - 1)]


def _leaf(tree, x):
    while isinstance(tree, list):
        tree = tree[2] if x[tree[0]] <= tree[1] else tree[3]
    return tree


def fit(xs, ys):
    n = len(xs)
    if n < 2 * MIN_LEAF or len(ys) != n:
        raise ValueError("Need at least 48 aligned inputs and labels")
    columns = {}
    for name in xs[0]:
        values = [x[name] for x in xs]
        ordered = sorted(values)
        if not all(map(isfinite, values)):
            raise ValueError(f"Bad input: {name}")
        bounds = sorted({ordered[n * k // BINS] for k in range(1, BINS)} - {ordered[-1]})
        if bounds:
            columns[name] = bounds, bytes(bisect_left(bounds, v) for v in values)
    if not all(map(isfinite, ys)):
        raise ValueError("Bad target")
    bias = fmean(ys)
    residual = [y - bias for y in ys]
    trees = []
    for _ in range(ROUNDS):
        tree = _tree(columns, residual, range(n), DEPTH)
        trees.append(tree)
        residual = [e - _leaf(tree, x) for e, x in zip(residual, xs)]
    return {"features": list(xs[0]), "bias": bias, "trees": trees}


def predict(model, x):
    return model["bias"] + sum(_leaf(tree, x) for tree in model["trees"])


def decide(score, cost):
    if not isfinite(score) or not isfinite(cost) or cost < 0:
        raise ValueError("Invalid forecast or cost")
    return 1 if score > cost else -1 if score < -cost else 0
