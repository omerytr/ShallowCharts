"""Short-window causal TCN and Transformer regressors in NumPy."""
import numpy as np

LENGTH = 8
WIDTH = 16
HEADS = 2
DILATIONS = (1, 2, 4)


def sequences(x, times, length=LENGTH):
    """Zero-pad on the left, resetting state after every missing five-minute slot."""
    if len(times) != len(x) or np.any(np.diff(times) <= 0):
        raise ValueError("Timestamps must be strictly increasing")
    indices = np.arange(len(times))[:, None] - np.arange(length - 1, -1, -1)
    runs = np.cumsum(np.r_[True, np.diff(times) != 300])
    valid = (indices >= 0) & (runs[indices.clip(min=0)] == runs[:, None])
    seq = x[indices.clip(min=0)].copy()
    seq[~valid] = 0
    return seq, valid


def init(kind, dim, seed=478):
    rng = np.random.default_rng(seed)
    def weight(n, m, scale=1.0):
        return (rng.standard_normal((n, m)) * (scale / np.sqrt(n))).astype("f")
    w = WIDTH
    p = dict(proj=weight(dim, w), out=weight(w, 1, .15), bias=np.zeros(1, "f"))
    if kind == "TCN":
        for d in DILATIONS:
            p[str(d)] = weight(2*w, w, .75)
    elif kind == "Transformer":
        p.update(pos=weight(LENGTH, w, .25), qkv=weight(w, 3*w, .7), mix=weight(w, w),
                 up=weight(w, 2*w), down=weight(2*w, w, .65))
    else:
        raise ValueError(kind)
    return p


def norm(x):
    z = x - x.mean(axis=-1, keepdims=True)
    inv = 1 / np.sqrt((z*z).mean(axis=-1, keepdims=True) + 1e-5)
    return z*inv, inv


def norm_back(g, y, inv):
    return inv * (g - g.mean(-1, keepdims=True) - y * (g*y).mean(-1, keepdims=True))


def cross(x, g):
    return x.reshape(-1, x.shape[-1]).T @ g.reshape(-1, g.shape[-1])


def objective(p, x, valid, target=None):
    """Return predictions in 10 bp units or mean Huber loss and analytical gradients."""
    batch, length, _ = x.shape
    width = p["proj"].shape[1]
    mask = valid[:, :, None]
    z = np.tanh(x @ p["proj"])
    if "qkv" not in p:
        h = z
        cache = []
        for d in DILATIONS:
            lag = np.zeros_like(h)
            lag[:, d:] = h[:, :-d]
            pair = np.concatenate([h, lag], axis=2)
            res = np.tanh(pair @ p[str(d)])
            h = (h + res) * mask
            cache.append((d, pair, res))
    else:
        unit = width // HEADS
        a = (z + p["pos"]) * mask
        q, k, v = (a @ p["qkv"]).reshape(batch, length, 3, HEADS, unit).transpose(2, 0, 3, 1, 4)
        scale = float(unit ** -.5)
        logits = (q @ k.swapaxes(-1, -2)) * scale
        allowed = np.tri(length, dtype=bool) & valid[:, None, None, :]
        logits = np.where(allowed, logits, -1e8)
        att = np.exp(logits - logits.max(-1, keepdims=True)) * allowed
        att /= np.maximum(att.sum(-1, keepdims=True), 1e-8)
        context = (att @ v).transpose(0, 2, 1, 3).reshape(batch, length, width)
        b, inv1 = norm(a + context @ p["mix"])
        hidden = np.tanh(b @ p["up"])
        h, inv2 = norm(b + hidden @ p["down"])
    y = (h[:, -1] @ p["out"]).ravel() + p["bias"]
    if target is None:
        return y
    err = y - target
    clipped = np.clip(err, -1, 1)
    loss = np.mean(clipped * (err - .5 * clipped))
    dy = clipped[:, None] / batch
    g = dict(out=h[:, -1].T @ dy, bias=dy.sum(0))
    dh = np.zeros_like(h)
    dh[:, -1] = dy @ p["out"].T
    if "qkv" not in p:
        for d, pair, res in reversed(cache):
            dh *= mask
            dr = dh * (1-res*res)
            g[str(d)] = cross(pair, dr)
            d_pair = dr @ p[str(d)].T
            dh += d_pair[:, :, :width]
            dh[:, :-d] += d_pair[:, d:, width:]
    else:
        dy2 = norm_back(dh, h, inv2)
        g["down"] = cross(hidden, dy2)
        d_hidden = (dy2 @ p["down"].T) * (1-hidden*hidden)
        g["up"] = cross(b, d_hidden)
        dy1 = norm_back(dy2 + d_hidden @ p["up"].T, b, inv1)
        g["mix"] = cross(context, dy1)
        dc = (dy1 @ p["mix"].T).reshape(batch, length, HEADS, unit).transpose(0, 2, 1, 3)
        dv = att.swapaxes(-1, -2) @ dc
        da = dc @ v.swapaxes(-1, -2)
        dl = (da - (da*att).sum(-1, keepdims=True)) * att * scale
        dq, dk = dl @ k, dl.swapaxes(-1, -2) @ q
        grad = np.stack([dq, dk, dv], axis=1).transpose(0, 3, 1, 2, 4).reshape(batch, length, 3*width)
        g["qkv"] = cross(a, grad)
        dh = (dy1 + grad @ p["qkv"].T) * mask
        g["pos"] = dh.sum(0)
    g["proj"] = cross(x, dh * (1-z*z))
    return loss, g


def fit_sequence(kind, seq, mask, y, epochs=5):
    """Deterministic minibatch Adam optimization. Caller supplies only the training partition."""
    p = init(kind, seq.shape[-1])
    rng = np.random.default_rng(204)
    m, v = ({k: np.zeros_like(w) for k, w in p.items()} for _ in range(2))
    step, curve = 0, []
    for _ in range(epochs):
        perm = rng.permutation(len(y))
        total = 0
        for i in range(0, len(y), 256):
            idx = perm[i:i+256]
            loss, g = objective(p, seq[idx], mask[idx], y[idx] / 10)
            total += float(loss) * len(idx)
            step += 1
            for k in p:
                m[k] = .9*m[k] + .1*g[k]
                v[k] = .999*v[k] + .001*g[k]**2
                p[k] -= .001 * (m[k]/(1-.9**step)) / (np.sqrt(v[k]/(1-.999**step)) + 1e-8)
        curve.append(total / len(y))
    return p, curve


def forecast(p, seq, mask):
    return np.concatenate([objective(p, seq[i:i+512], mask[i:i+512])
                           for i in range(0, len(seq), 512)]) * 10
