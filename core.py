#!/usr/bin/env python3
"""Core solver for 0/1 Knapsack Blitz v7 (imported lazily by main.py).

Holds the paths the dev examples and most hidden tests need: the Lagrangian
core, the capacity SWAR DP, the weight-class prune, and the per-case
dispatch. The value SWAR DP, the packed meet-in-the-middle and the Pareto
frontier live in heavy.py, imported only when the dispatch picks one of
them. All algorithms and answers are identical to v6; only the module
boundary moved again (v6's solver.py split in two) and the dispatch
coefficients are recalibrated from measured times (SWAR-capacity beats
packed MITM ~2x on small cores, so MITM no longer wins them).
"""
import math
import os
import sys

_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)

_SETUP_CACHE = {}


def _swar_setup(lanes, k):
    """Shared SWAR constants for lanes of k value bits + 1 guard bit.
    Returns (L, ones, H, mask, lowmask). Cached per (lanes, k): the
    `ones` build is the expensive part (a bigint division, or a byte
    pattern build for large rows)."""
    key = (lanes, k)
    ent = _SETUP_CACHE.get(key)
    if ent is not None:
        return ent
    L = k + 1
    total = lanes * L
    if total >= 8000:
        # ones has a 1 bit every L bits; the bit pattern repeats every
        # lcm(8, L) bits, so build one period as bytes and repeat it
        # (C-level), then clear any bits >= total in the last byte.
        g = math.gcd(8, L)
        pbits = 8 * L // g
        pbytes = pbits // 8
        pat = 0
        for j in range(pbits // L):
            pat |= 1 << (j * L)
        pb = pat.to_bytes(pbytes, "little")
        nbytes = (total + 7) // 8
        b = bytearray(pb * ((nbytes + pbytes - 1) // pbytes))
        del b[nbytes:]
        rem = total - 8 * (nbytes - 1)
        if rem < 8:
            b[-1] &= (1 << rem) - 1
        ones = int.from_bytes(b, "little")
    else:
        ones = ((1 << total) - 1) // ((1 << L) - 1)
    H = ones << k
    mask = (1 << total) - 1
    lowmask = (1 << k) - 1
    ent = (L, ones, H, mask, lowmask)
    _SETUP_CACHE[key] = ent
    return ent


def swar_capacity(ws, vs, W, tv):
    """Max value, capacity W. Packs dp[w] (max value, < 2**k) into lanes of
    k+1 bits in one bigint; one item update = a few bigint ops in C.
    Lane-wise max via the guard-bit subtraction trick (no borrow ever
    crosses a lane: each lane's minuend is 2**k + a with a < 2**k, so the
    effective minuend is always >= the subtrahend lane)."""
    k = tv.bit_length()
    L, ones, H, mask, lowmask = _swar_setup(W + 1, k)
    dp = 0
    for wt, v in zip(ws, vs):
        # Add v BEFORE shifting: lanes below wt shift in as 0 (item cannot
        # fit there), lanes >= wt get dp[w-wt] + v. Adding after the shift
        # would wrongly credit v to lanes below wt. No overflow: lane+v
        # <= tv_prev + v <= tv < 2**k, so no carry into the guard bit.
        cand = ((dp + v * ones) << (wt * L)) & mask
        t = ((dp | H) - cand) & H
        sel = (t >> k) * lowmask
        dp = cand ^ ((dp ^ cand) & sel)
    return (dp >> (W * L)) & ((1 << k) - 1)


def lagrangian_core(ws, vs, W):
    """Exact Lagrangian core reduction. Sort by efficiency (float order is
    fine: ANY lambda gives a valid bound, only tightness varies). With
    lambda = p/q from the break item, u_i = v_i*q - p*w_i (exact ints),
    U = (p*W + sum max(0,u_i))/q, D = q*(U - L) where L is a greedy
    feasible value. Fix out iff u_i <= -D, fix in iff u_i >= D.
    Safe because the final answer is max(L, Vin + core_opt): any solution
    beating L must exclude every fixed-out item and include every
    fixed-in one. Returns (vin, win, core_ws, core_vs, L)."""
    n = len(ws)
    eff = [v / w for v, w in zip(vs, ws)]
    order = sorted(range(n), key=eff.__getitem__, reverse=True)
    # greedy lower bound + break item in one pass over efficiency order
    cap = W
    L = 0
    cum = 0
    b = -1
    best1 = 0
    for i in order:
        w = ws[i]
        v = vs[i]
        if v > best1:
            best1 = v
        if w <= cap:
            cap -= w
            L += v
        cum += w
        if b < 0 and cum > W:
            b = i
    if best1 > L:
        L = best1
    if b < 0:
        # everything fits (caller should have caught this); be safe
        return sum(vs), sum(ws), [], [], L
    p, q = vs[b], ws[b]
    S = 0
    us = [0] * n
    for i in range(n):
        u = vs[i] * q - p * ws[i]
        us[i] = u
        if u > 0:
            S += u
    D = p * W + S - q * L  # q*(U - L) >= 0
    vin = 0
    win = 0
    cws = []
    cvs = []
    for i in range(n):
        u = us[i]
        if u <= -D:
            pass
        elif u >= D:
            vin += vs[i]
            win += ws[i]
        else:
            cws.append(ws[i])
            cvs.append(vs[i])
    return vin, win, cws, cvs, L


def prune_buckets(buckets, W):
    """Weight-class prune from buckets (values grouped by weight).
    Returns (ws, vs, tw, tv) after keeping, per weight w, only the top
    W//w values."""
    ws = []
    vs = []
    tw = 0
    tv = 0
    for w in range(1, W + 1):
        vals = buckets[w]
        if not vals:
            continue
        k = W // w
        if len(vals) > k:
            vals.sort(reverse=True)
            vals = vals[:k]
        tw += w * len(vals)
        tv += sum(vals)
        ws.extend([w] * len(vals))
        vs.extend(vals)
    return ws, vs, tw, tv


def solve_case(ws, vs, tw, tv, W):
    n = len(ws)
    if n == 0:
        return 0
    if tw <= W:
        return tv
    if n == 1:
        return vs[0]
    if n == 2:
        return vs[0] + vs[1] if ws[0] + ws[1] <= W else max(vs[0], vs[1])
    # The parse-level bucket path in solve_one already intercepts every
    # case with n > 500 and W <= 200, and the core below collapses the
    # rest, so no weight-class prune branch is needed here (v4's was dead
    # after that interception).
    # Lagrangian core reduction when the DP/MITM work is large enough to
    # be worth the O(n) exact pass.
    vin = 0
    win = 0
    L = 0
    if n >= 25:
        vin, win, cws, cvs, L = lagrangian_core(ws, vs, W)
        if win > W:
            return L
        ws, vs = cws, cvs
        n = len(ws)
        W = W - win
        tw = sum(ws)
        tv = sum(vs)
        if n == 0:
            return max(L, vin)
        if tw <= W:
            return max(L, vin + tv)
        # NOTE: no n == 1 / n == 2 shortcut here: core items need not
        # fit in the reduced capacity W, so dispatch must decide.
        # (The pre-core shortcuts above are safe only because extraction
        # guarantees every item weighs at most the original W.)
    # Dispatch on calibrated time estimates (microseconds, measured on
    # this VM against the v6 methods, recalibrated 2026-12-09 for v7:
    # SWAR ~ 11 bigint ops/item, each ~max(0.10, bytes/10000) us plus
    # ~2 us setup; MITM ~ 2**(n/2) * 0.5 us plus ~4 us fixed. The v6
    # coefficients (bytes/4000, 0.35) overestimated SWAR ~2.7x and
    # underestimated MITM, so the dispatch picked MITM for small cores
    # where SWAR is ~2x faster (p1 cores: MITM 1.48 ms vs SWAR 0.74 ms;
    # f09 cores: 3.11 ms vs 1.47 ms). Value DP's lanes are tv+1,
    # capacity DP's are W+1.
    k_cap = tv.bit_length() + 1
    cap_bytes = (W + 1) * k_cap / 8
    k_val = (W + 1 + tw).bit_length() + 1
    val_bytes = (tv + 1) * k_val / 8
    op_cap = 0.10 if cap_bytes < 400 else cap_bytes / 10000
    op_val = 0.10 if val_bytes < 400 else val_bytes / 10000
    cap_cost = 2 + n * 11 * op_cap
    val_cost = 2 + n * 11 * op_val
    mitm_cost = (1 << (n // 2)) * 0.5 + 4 if n <= 34 else None
    # If heavy.py is not imported yet, the value/MITM methods also pay
    # its compile (~1000 us). Charge it to their estimates, so a marginal
    # MITM win on a tiny core does not drag in an import that costs 100x
    # the saving (p1 cases 11/18, f04, f07: MITM won by <100 us).
    if "heavy" not in sys.modules:
        val_cost += 1000
        if mitm_cost is not None:
            mitm_cost += 1000
    costs = [(cap_cost, 0), (val_cost, 1)]
    if mitm_cost is not None:
        costs.append((mitm_cost, 2))
    costs.sort()
    method = costs[0][1]
    if method == 0:
        ans = swar_capacity(ws, vs, W, tv)
    elif method == 1:
        import heavy as _heavy
        ans = _heavy.swar_value(ws, vs, W, tv, tw)
    elif method == 2:
        import heavy as _heavy
        ans = _heavy.meet_in_the_middle(ws, vs, W)
    else:
        ans = swar_capacity(ws, vs, W, tv)
    return max(L, vin + ans)


def solve_one(nums, i, n, W):
    """Solve one hard case from the flat int list: items start at index i
    (2*n ints: w, v pairs). The stub has already ruled out all-fit and
    n <= 16, so this handles the parse-level fast paths (big-n tiny-W
    buckets) and then the full solve_case pipeline. Usable items are
    extracted by iterating zip() over two C-level slices (measured faster
    than the index loop on large cases)."""
    end = i + 2 * n
    if n > 500 and W <= 200:
        # Big-n, tiny-W case (f08 shape): scan straight into weight
        # buckets, prune per class, then solve. Skips building ws/vs
        # and the prune's regrouping pass.
        buckets = [[] for _ in range(W + 1)]
        app = [b.append for b in buckets]
        for w, v in zip(nums[i:end:2], nums[i + 1:end:2]):
            if w <= W and v > 0:
                app[w](v)
        ws, vs, tw, tv = prune_buckets(buckets, W)
        return tv if tw <= W else solve_case(ws, vs, tw, tv, W)
    ws = []
    vs = []
    tw = 0
    tv = 0
    for w, v in zip(nums[i:end:2], nums[i + 1:end:2]):
        if w <= W and v > 0:
            ws.append(w)
            vs.append(v)
            tw += w
            tv += v
    return solve_case(ws, vs, tw, tv, W)
