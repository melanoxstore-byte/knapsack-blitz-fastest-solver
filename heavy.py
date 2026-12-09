#!/usr/bin/env python3
"""Heavy solver for 0/1 Knapsack Blitz v7 (imported lazily by core.py).

Holds everything most cases never need: the value SWAR DP, the packed
meet-in-the-middle, and the Pareto frontier (kept as the cross-check
reference for check.py). All algorithms and answers are identical to v6;
only the module boundary moved (v6's solver.py split into core.py +
heavy.py). Imported once per run, and only when the dispatch in core.py
actually picks the value DP or the packed MITM.
"""
from core import _swar_setup


def swar_value(ws, vs, W, tv, tw):
    """Min weight per exact value, packed the same way (lane-wise min).
    Lane k = bit_length(W + 1 + tw): sentinel W+1 plus all weights stays
    below 2**k, so no lane ever carries into its guard bit. Answer =
    highest lane whose min weight is <= W, read off the guard bits of one
    SWAR comparison (no per-lane scan)."""
    k = (W + 1 + tw).bit_length()
    L, ones, H, mask, lowmask = _swar_setup(tv + 1, k)
    S = W + 1  # sentinel: infeasible
    LOW = S * ones
    dp = LOW & ~((1 << L) - 1)  # lane 0 = 0 (value 0 needs weight 0)
    for wt, v in zip(ws, vs):
        # Add wt BEFORE shifting (same reason as capacity DP). Lanes
        # below v shift in as 0, but must be the sentinel, not 0: OR in
        # LOW masked to lanes < v. No overflow: lane+wt <= W+1+tw < 2**k.
        cand = ((dp + wt * ones) << (v * L)) & mask
        cand |= LOW & ((1 << (v * L)) - 1)
        t = ((dp | H) - cand) & H
        sel = (t >> k) * lowmask
        dp = dp ^ ((dp ^ cand) & sel)
    # lanes with dp <= W: compare C = W*ones against dp (W, not W+1:
    # sentinel lanes hold exactly W+1 and must NOT count as feasible).
    C = W * ones
    t = ((C | H) - dp) & H
    return (t.bit_length() - 1 - k) // L


def frontier(ws, vs, W):
    pairs = [(0, 0)]
    for wt, v in zip(ws, vs):
        cand = [(w + wt, val + v) for w, val in pairs if w + wt <= W]
        merged = sorted(pairs + cand)
        out = []
        best = -1
        for w, val in merged:
            if val > best:
                best = val
                out.append((w, val))
        pairs = out
    return pairs[-1][1]


def _prune_packed(sums):
    """Keep the Pareto frontier of packed (weight<<64 | value) ints,
    which arrive sorted by weight (weight is the high field): keep an
    entry iff its value strictly exceeds every lighter entry's."""
    M64 = (1 << 64) - 1
    out = []
    best = -1
    app = out.append
    for s in sums:
        v = s & M64
        if v > best:
            best = v
            app(s)
    return out


def _enum_thresh(pw, pv, W, thresh=1024):
    """Enumerate one half's subset sums as packed ints, keeping the list
    sorted and pruning it to its Pareto frontier whenever it passes
    `thresh` entries. `sums` is sorted (invariant), so the shifted list
    (adding a constant preserves order) is sorted too and `sorted` merges
    the two runs in C (Timsort run detection). The weight filter
    `s < lim` is exactly `weight(s+d) <= W`.
    Adaptive: if a prune removes <5% of the list, pruning is not helping
    (near-proportional values keep every subset Pareto-optimal), so stop
    pruning incrementally and only prune once at the end. This keeps the
    random case fast (pruning collapses it) and the proportional case
    fast (no wasted prune passes)."""
    LIMW = (W + 1) << 64
    sums = [0]
    do_prune = True
    for wt, v in zip(pw, pv):
        d = (wt << 64) | v
        lim = LIMW - d
        shifted = [s + d for s in sums if s < lim]
        merged = sorted(sums + shifted)
        if do_prune and len(merged) > thresh:
            pruned = _prune_packed(merged)
            if len(pruned) >= 0.95 * len(merged):
                do_prune = False
            sums = pruned
        else:
            sums = merged
    return _prune_packed(sums)


def meet_in_the_middle(ws, vs, W):
    """Both halves are enumerated with incremental Pareto pruning, then the
    SMALLER pruned list is combined with the larger one by a two-pointer
    scan (no bisect call per entry): both frontiers are sorted by weight
    with values strictly increasing, so as the smaller list's weight
    grows, the remaining capacity only shrinks and the pointer into the
    larger list only moves left; the value at the pointer is the best
    partner. This beats a per-entry bisect when the frontier is large."""
    n = len(ws)
    h = n // 2
    L = _enum_thresh(ws[:h], vs[:h], W)
    R = _enum_thresh(ws[h:], vs[h:], W)
    if len(L) <= len(R):
        rw = [s >> 64 for s in R]
        rv = [s & ((1 << 64) - 1) for s in R]
        ans = 0
        j = len(R) - 1
        for s in L:
            w = s >> 64
            v = s & ((1 << 64) - 1)
            rem = W - w
            while j >= 0 and rw[j] > rem:
                j -= 1
            if j >= 0:
                tot = v + rv[j]
                if tot > ans:
                    ans = tot
        return ans
    lw = [s >> 64 for s in L]
    lv = [s & ((1 << 64) - 1) for s in L]
    ans = 0
    j = len(L) - 1
    for s in R:
        w = s >> 64
        v = s & ((1 << 64) - 1)
        rem = W - w
        while j >= 0 and lw[j] > rem:
            j -= 1
        if j >= 0:
            tot = v + lv[j]
            if tot > ans:
                ans = tot
    return ans
