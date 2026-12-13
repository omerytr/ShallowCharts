"""Three compact histogram boosting variants implemented here, plus optional vendor engines."""
import numpy as np

LOCAL = ("LeafWise", "DepthWise", "Symmetric")
VENDOR = ("LightGBM", "XGBoost", "CatBoost")
ROUNDS, RATE, MAX_BINS, L2 = 80, .06, 32, 25.


def _split(ids, cols, encoded, residual, min_count, penalty):
    # Each column has its own integer bins calculated on training features.
    best = (0., None, None)
    total = residual[ids]
    base = total.sum()**2 / (len(ids)+penalty)
    for j in cols:
        values = encoded[j, ids]
        n = np.bincount(values, minlength=MAX_BINS).cumsum()[:-1]
        right = len(ids) - n
        s = np.bincount(values, total, minlength=MAX_BINS).cumsum()[:-1]
        gain = s*s/(n+penalty) + (total.sum()-s)**2/(right+penalty) - base
        gain[(n < min_count) | (right < min_count)] = -np.inf
        k = gain.argmax()
        if gain[k] > best[0]:
            best = float(gain[k]), int(j), int(k)
    return best


def _grow(kind, indices, cols, encoded, residual, min_count):
    # Nodes are [feature, bin, left, right]. A float stores a shrunk leaf estimate.
    penalty = L2 if kind == "DepthWise" else 10.
    nodes, candidates = [], {}
    def add(ids, depth):
        node = len(nodes)
        nodes.append(float(RATE * residual[ids].sum() / (len(ids)+penalty)))
        if depth < (3 if kind == "DepthWise" else 6) and len(ids) >= 2*min_count:
            gain, j, k = _split(ids, cols, encoded, residual, min_count, penalty)
            if j is not None:
                candidates[node] = (gain, j, k, ids, depth)
        return node

    add(indices, 0)
    while candidates and len(nodes) < 15:
        node = max(candidates, key=lambda n: candidates[n][0]) if kind == "LeafWise" else min(candidates)
        _, j, k, ids, depth = candidates.pop(node)
        left = encoded[j, ids] <= k
        nodes[node] = [j, k, add(ids[left], depth + 1), add(ids[~left], depth + 1)]
    return dict(nodes=nodes)


def _symmetric(indices, cols, encoded, residual, min_count):
    # Every node at a given level uses the same split, chosen by total gain.
    group = np.zeros(len(indices), dtype=np.int32)
    splits, values = [], residual[indices]
    for depth in range(4):
        size = 2**depth
        counts = np.bincount(group, minlength=size)[:, None]
        sums = np.bincount(group, values, minlength=size)[:, None]
        parent = sums**2 / (counts + L2)
        best = (0., None, None)
        for j in cols:
            flat = group*MAX_BINS + encoded[j, indices]
            n = np.bincount(flat, minlength=size*MAX_BINS).reshape(size, -1).cumsum(1)[:, :-1]
            s = np.bincount(flat, values, minlength=size*MAX_BINS).reshape(size, -1).cumsum(1)[:, :-1]
            gain = (s*s/(n+L2) + (sums-s)**2/(counts-n+L2) - parent).sum(0)
            gain[((n < min_count) | (counts-n < min_count)).any(0)] = -np.inf
            k = gain.argmax()
            if gain[k] > best[0]:
                best = float(gain[k]), int(j), int(k)
        _, j, k = best
        if j is None:
            break
        splits.append([j,k])
        group = 2*group + (encoded[j, indices] > k)
    size = 2**len(splits)
    leaves = RATE * np.bincount(group, values, minlength=size) / (np.bincount(group, minlength=size)+L2)
    return dict(splits=splits, leaves=leaves.tolist())


def encode(x, cuts):
    return np.array([np.searchsorted(bounds, col) for bounds, col in zip(cuts, x.T)], dtype=np.uint8)


def predict_tree(tree, codes):
    out = np.zeros(codes.shape[1])
    if "splits" in tree:
        ids = np.zeros(len(out), dtype=int)
        for j,k in tree["splits"]:
            ids = 2*ids + (codes[j] > k)
        return np.array(tree["leaves"])[ids]
    def visit(num, idx):
        node = tree["nodes"][num]
        if isinstance(node, list):
            j, k, a, b = node
            left = codes[j, idx] <= k
            visit(a, idx[left])
            visit(b, idx[~left])
        else:
            out[idx] = node
    visit(0, np.arange(len(out)))
    return out


def train(x, y, kind, rounds=ROUNDS):
    if kind not in LOCAL:
        raise ValueError(kind)
    q = np.arange(1, MAX_BINS) / MAX_BINS
    cuts = [np.unique(b).tolist() for b in np.quantile(x, q, axis=0).T]
    codes = encode(x, cuts)
    rng = np.random.default_rng(461)
    bias = float(y.mean())
    residual = y - bias
    trees = []
    for _ in range(rounds):
        ids = np.sort(rng.choice(len(x), int(.8 * len(x)), replace=False))
        cols = rng.choice(x.shape[1], int(.8*x.shape[1]), replace=False)
        count = max(24, len(x)//400)
        if kind == "Symmetric":
            tree = _symmetric(ids, cols, codes, residual, count)
        else:
            tree = _grow(kind, ids, cols, codes, residual, count)
        residual -= predict_tree(tree, codes)
        trees.append(tree)
    return dict(cuts=cuts, bias=bias, trees=trees)


def predict(model, x):
    codes = encode(x, model["cuts"])
    return model["bias"] + sum(predict_tree(t, codes) for t in model["trees"])


def library(kind, path, x, y=None):
    """Optional original libraries. Fitting and scoring are distinct operations."""
    if kind == "LightGBM":
        import lightgbm as lgb
        if y is None:
            return lgb.Booster(model_file=str(path)).predict(x, num_threads=3)
        params = dict(objective="regression", learning_rate=RATE, num_leaves=8, max_depth=6,
                      min_data_in_leaf=48, verbosity=-1, num_threads=3, seed=461, lambda_l2=L2)
        lgb.train(params, lgb.Dataset(x, label=y), num_boost_round=ROUNDS).save_model(str(path))
    elif kind == "XGBoost":
        import xgboost as xgb
        if y is None:
            model = xgb.Booster()
            model.load_model(str(path))
            return model.inplace_predict(x)
        params = dict(objective="reg:squarederror", eta=RATE, max_depth=3, min_child_weight=48,
                      reg_lambda=L2, nthread=3, seed=461, tree_method="hist")
        xgb.train(params, xgb.DMatrix(x, label=y), num_boost_round=ROUNDS).save_model(str(path))
    elif kind == "CatBoost":
        from catboost import CatBoostRegressor
        model = CatBoostRegressor(iterations=ROUNDS, depth=4, learning_rate=RATE, random_seed=461,
                                  l2_leaf_reg=L2, thread_count=3, verbose=False, allow_writing_files=False)
        if y is None:
            model.load_model(str(path))
            return model.predict(x)
        model.fit(x, y)
        model.save_model(str(path))
    else:
        raise ValueError(kind)
