"""Small, dependency-free statistics helpers for strict factor research.

These are deliberately explicit and deterministic:
- Newey-West (Bartlett) HAC test for the mean of a daily IC series;
- circular block bootstrap for the same mean, with a derived seed;
- Benjamini-Hochberg q-values over the full declared candidate family.

They are diagnostics at this slice.  No p-value here can turn an IC into a
trading signal, and these helpers do not replace a pre-registered test family.
"""
from __future__ import annotations

import hashlib
import math
from itertools import combinations
from statistics import NormalDist
from typing import Any, Iterable

import numpy as np
import pandas as pd


def _clean(values: Iterable[float]) -> np.ndarray:
    arr = np.asarray(list(values), dtype="float64")
    return arr[np.isfinite(arr)]


def _norm_sf(z: float) -> float:
    """Upper-tail normal probability P(Z >= z)."""
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def hac_mean_test(values: Iterable[float], lags: int | None = None) -> dict[str, Any] | None:
    """Newey-West/HAC one-sided test of H0: mean <= 0 on a daily IC series."""
    arr = _clean(values)
    n = int(len(arr))
    if n < 5:
        return None
    if lags is None:
        lags = max(1, min(n - 2, 5))
    lags = int(lags)
    if lags < 0 or n <= lags + 1:
        return None
    mean = float(np.mean(arr))
    e = arr - mean
    gamma0 = float(np.dot(e, e) / n)
    long_var = gamma0
    for lag in range(1, lags + 1):
        gamma = float(np.dot(e[lag:], e[:-lag]) / n)
        long_var += 2.0 * (1.0 - lag / (lags + 1.0)) * gamma
    long_var = max(long_var, 0.0)
    if long_var <= 1e-18:
        return {"n": n, "lags": lags, "mean": mean, "se": None, "t": None, "pOneSided": None}
    se = math.sqrt(long_var / n)
    t_stat = mean / se if se > 0 else None
    p_value = _norm_sf(float(t_stat)) if t_stat is not None and math.isfinite(t_stat) else None
    return {
        "n": n,
        "lags": lags,
        "mean": mean,
        "se": se if math.isfinite(se) else None,
        "t": float(t_stat) if t_stat is not None and math.isfinite(t_stat) else None,
        "pOneSided": p_value,
    }


def seed_from_text(text: str) -> int:
    """Stable 63-bit seed derived from a manifest/candidate label."""
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big") & ((1 << 63) - 1)


def block_bootstrap_mean(
    values: Iterable[float],
    *,
    block_length: int = 6,
    n_boot: int = 1000,
    seed: str = "",
    alpha: float = 0.05,
) -> dict[str, Any] | None:
    """Circular block bootstrap, one-sided lower quantile and P(boot mean <= 0)."""
    arr = _clean(values)
    n = int(len(arr))
    block_length = max(1, int(block_length))
    if n < block_length * 2 or n_boot < 10:
        return None
    rng = np.random.default_rng(seed_from_text(seed))
    n_blocks = int(math.ceil(n / block_length))
    starts = rng.integers(0, n, size=(n_boot, n_blocks))
    offsets = np.arange(block_length, dtype="int64")
    idx = (starts[:, :, None] + offsets[None, None, :]) % n
    samples = arr[idx].reshape(n_boot, -1)[:, :n]
    boot_means = samples.mean(axis=1)
    lower = float(np.quantile(boot_means, alpha))
    p_value = float(np.mean(boot_means <= 0.0))
    return {
        "n": n,
        "blockLength": block_length,
        "nBoot": int(n_boot),
        "seed": seed,
        "mean": float(np.mean(arr)),
        "lower": lower,
        "alpha": alpha,
        "pOneSided": p_value,
    }


def bh_fdr(p_values: dict[str, float | None]) -> dict[str, float | None]:
    """Benjamini-Hochberg q-values; missing p-values stay in the family size."""
    items: list[tuple[str, float]] = []
    for key, value in p_values.items():
        if value is not None and math.isfinite(float(value)):
            items.append((key, float(value)))
    m = len(p_values)
    out: dict[str, float | None] = {key: None for key in p_values}
    if not items or m == 0:
        return out
    items.sort(key=lambda item: (item[1], item[0]))
    running = 1.0
    for index in range(len(items) - 1, -1, -1):
        key, p_value = items[index]
        running = min(running, p_value * m / (index + 1))
        out[key] = float(running)
    return out


def ic_diagnostics(values: Iterable[float], *, horizon: int, seed: str, n_boot: int = 1000) -> dict[str, Any]:
    """Pre-pack HAC + circular block bootstrap for a direction-adjusted IC series."""
    arr = _clean(values)
    return {
        "days": int(len(arr)),
        "hac": hac_mean_test(arr, lags=max(1, int(horizon))),
        "bootstrap": block_bootstrap_mean(
            arr, block_length=max(2, int(horizon) + 1), n_boot=n_boot, seed=seed
        ),
        "note": "诊断性统计；本切片未纳入 screen 硬门槛。",
    }


def _sharpe(returns: np.ndarray) -> float | None:
    if len(returns) < 2:
        return None
    std = float(np.std(returns, ddof=1))
    if not math.isfinite(std) or std <= 1e-15:
        return None
    return float(np.mean(returns) / std)


def deflated_sharpe_ratio(
    returns: Iterable[float],
    *,
    n_trials: int,
    trial_sharpe_variance: float,
) -> dict[str, Any] | None:
    """Deflated Sharpe ratio diagnostic (Bailey/López de Prado), per-period SR.

    ``trial_sharpe_variance`` is the variance of Sharpe estimates across the
    declared trial family.  If the variance is unknown or the family is < 2,
    fail closed (return None) instead of pretending to deflate.
    """
    arr = _clean(returns)
    n = int(len(arr))
    if n < 4 or n_trials < 2 or not math.isfinite(trial_sharpe_variance) or trial_sharpe_variance <= 1e-18:
        return None
    sr = _sharpe(arr)
    if sr is None:
        return None
    std = float(np.std(arr, ddof=1))
    z = (arr - float(np.mean(arr))) / std
    skew = float(np.mean(z ** 3))
    kurt = float(np.mean(z ** 4))
    denominator = 1.0 - skew * sr + ((kurt - 1.0) / 4.0) * sr * sr
    if not math.isfinite(denominator) or denominator <= 1e-18:
        return None
    normal = NormalDist()
    euler = 0.5772156649015329
    sr_zero = math.sqrt(float(trial_sharpe_variance)) * (
        (1.0 - euler) * normal.inv_cdf(1.0 - 1.0 / n_trials)
        + euler * normal.inv_cdf(1.0 - 1.0 / (n_trials * math.e))
    )
    z_stat = (sr - sr_zero) * math.sqrt(n - 1.0) / math.sqrt(denominator)
    return {
        "sharpe": sr,
        "nTrials": int(n_trials),
        "trialSharpeVariance": float(trial_sharpe_variance),
        "srZero": sr_zero,
        "skew": skew,
        "kurtosis": kurt,
        "z": z_stat,
        "dsr": float(normal.cdf(z_stat)),
        "note": "诊断性 DSR，使用验证/留出逐期净收益和全体候选的 Sharpe 方差；不是 gate。",
    }


def cscv_pbo(returns_by_candidate: dict[str, dict[str, float]], *, n_splits: int = 10) -> dict[str, Any] | None:
    """Combinatorially symmetric cross-validation PBO diagnostic.

    Input is ``{candidate: {period_label: net_return}}``.  The common periods
    are kept; if the panel is too small this returns None rather than guessing.
    """
    if len(returns_by_candidate) < 2:
        return None
    frame = pd.DataFrame(returns_by_candidate)
    frame = frame.dropna(how="any")
    n = len(frame)
    if n < 8:
        return None
    splits = min(int(n_splits), n)
    if splits % 2:
        splits -= 1
    if splits < 4:
        return None
    usable = (n // splits) * splits
    frame = frame.iloc[:usable]
    blocks = [np.arange(i * (usable // splits), (i + 1) * (usable // splits)) for i in range(splits)]
    ratios: list[float] = []
    for chosen in combinations(range(splits), splits // 2):
        is_idx = np.concatenate([blocks[i] for i in chosen])
        oos_idx = np.concatenate([blocks[i] for i in range(splits) if i not in chosen])
        is_ret = frame.iloc[is_idx]
        oos_ret = frame.iloc[oos_idx]
        is_sharpe = is_ret.mean() / is_ret.std(ddof=1).replace(0, np.nan)
        if not np.isfinite(is_sharpe.to_numpy()).any():
            continue
        best = str(is_sharpe.idxmax())
        oos_sharpe = oos_ret.mean() / oos_ret.std(ddof=1).replace(0, np.nan)
        if not np.isfinite(oos_sharpe.to_numpy()).any() or not np.isfinite(oos_sharpe.get(best, np.nan)):
            continue
        chosen_oos = float(oos_sharpe[best])
        ratios.append(float((oos_sharpe <= chosen_oos).mean()))
    if not ratios:
        return None
    return {
        "pbo": float(np.mean(np.asarray(ratios) <= 0.5)),
        "splits": splits,
        "combinations": len(ratios),
        "candidates": len(returns_by_candidate),
        "periods": int(n),
        "note": "CSCV PBO 诊断；样本期较短时不稳定，不是 gate。",
    }


def cpcv_best_sharpe(returns_by_candidate: dict[str, dict[str, float]], *, n_splits: int = 4) -> dict[str, Any] | None:
    """Combinatorial purged-CV-style diagnostic for selection paths.

    Each path selects the best candidate on half the non-overlapping periods
    and records that candidate's Sharpe on the complementary periods.  It is
    a short-panel diagnostic only, never a gate.
    """
    if len(returns_by_candidate) < 2:
        return None
    frame = pd.DataFrame(returns_by_candidate).dropna(how="any")
    n = len(frame)
    splits = min(int(n_splits), n)
    if splits % 2:
        splits -= 1
    if splits < 4 or n < splits * 2:
        return None
    usable = (n // splits) * splits
    frame = frame.iloc[:usable]
    size = usable // splits
    blocks = [np.arange(i * size, (i + 1) * size) for i in range(splits)]
    test_sharpes: list[float] = []
    for chosen in combinations(range(splits), splits // 2):
        train_idx = np.concatenate([blocks[i] for i in chosen])
        test_idx = np.concatenate([blocks[i] for i in range(splits) if i not in chosen])
        train = frame.iloc[train_idx]
        test = frame.iloc[test_idx]
        train_sharpe = train.mean() / train.std(ddof=1).replace(0, np.nan)
        if not np.isfinite(train_sharpe.to_numpy()).any():
            continue
        best = str(train_sharpe.idxmax())
        test_std = float(test[best].std(ddof=1))
        if not np.isfinite(test_std) or test_std <= 1e-15:
            continue
        test_sharpes.append(float(test[best].mean() / test_std))
    if not test_sharpes:
        return None
    arr = np.asarray(test_sharpes, dtype="float64")
    return {
        "paths": len(test_sharpes),
        "splits": splits,
        "candidates": len(returns_by_candidate),
        "periods": int(usable),
        "meanBestOosSharpe": float(np.mean(arr)),
        "medianBestOosSharpe": float(np.median(arr)),
        "positivePathShare": float(np.mean(arr > 0)),
        "note": "组合路径诊断：一半区间选最佳、另一半评估；仅诊断、未进入 gate，短样本不稳定。",
    }
