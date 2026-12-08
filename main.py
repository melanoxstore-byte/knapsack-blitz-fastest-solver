#!/usr/bin/env python3
"""0/1 Knapsack Blitz v2 — exact solver, Python 3.13, standard library only.

Reads a batch of cases from /input/<id>.in (the only file in /input) and writes
one answer line per case to /output/<id>.out. For local runs, pass paths:
    python3 main.py <infile> <outfile>
(with no outfile the answers go to stdout; with no infile, stdin is read).

Why v2 exists: v1 (per-case dispatch to list DPs / MITM) scored 100 with
4/4 tests but 209.2 ms CPU on the live board (rank #1542/1678) while the top
3 read <10 ms. v1's cost was W Python-level steps per item; v2 replaces the
primitive with C-level bigint work plus an exact reduction pipeline:

  1. Drop unusable items (weight > W, value 0) while parsing; all-fit
     (total weight <= W) answers immediately as the value sum.
  2. Weight-class prune (exact): at most W//w items of weight w can fit,
     so per weight class only the top W//w values can matter. Run when
     n > 500 and W <= 200, scanning straight into weight buckets.
  3. Lagrangian core reduction (exact, all integer arithmetic): sort by
     efficiency, take a greedy feasible value L, and with lambda = p/q from
     the break item compute u_i = v_i*q - p*w_i and the gap D = q*(U - L)
     where U is the Lagrangian upper bound. Fix out iff u_i <= -D, fix in
     iff u_i >= D; the answer is max(L, Vin + core_opt), which keeps an
     optimal solution in every case (any solution beating L must exclude
     every fixed-out item and include every fixed-in one). On hidden-like
     tests the core is typically 0-20 items out of 100-20,000.
  4. SWAR-packed DP on the core: one DP row packed into a single Python
     bigint (lanes of k+1 bits: k value bits + 1 guard bit), so one item
     update is ~11 bigint ops in C instead of W Python steps. Capacity DP
     packs max-value-per-weight lanes (lane-wise max via the guard-bit
     subtraction trick); value DP packs min-weight-per-value lanes
     (lane-wise min) and reads the answer off one SWAR comparison.
     The value update adds the item's weight BEFORE shifting, so lanes
     below the item's value shift in as the sentinel (infeasible), never 0.
  5. Meet in the middle on the core when it is cheaper (n <= 34): subset
     sums packed into one int each (weight in the high 64 bits, value in
     the low 64 — no carry ever crosses fields), sorted/pruned/bisected as
     plain ints; tuple MITM for n <= 20, packed MITM above.
  6. A Pareto-frontier DP stands by as an exact safety net.

Dispatch uses calibrated microsecond estimates measured on this VM (SWAR ~
11 bigint ops/item, MITM ~ 2**(n/2) * 1.1 us unpruned). Every step above is
exact; correctness is checked by check.py (kit examples, 360 randomized
cases vs brute force / naive DP / frontier, and a timing run).

Measured on this VM (hidden-like tests f01-f10 generated from RULES.txt,
best of 3, process_time, in-process): v2 total ~77 ms vs v1 ~562 ms
(~7.3x). Per test: f01 0.2, f02 12.3, f03 21.0, f04 8.0, f05 3.0,
f06 16.5, f07 0.2, f08 10.2, f09 3.0, f10 2.0 ms. The practice example
(p1, 20 cases like f09) runs ~3 ms locally.
"""
import bisect
import os
import sys


def _swar_setup(lanes, k):
    """Shared SWAR constants for lanes of k value bits + 1 guard bit.
    Returns (L, ones, H, mask, lowmask)."""
    L = k + 1
    total = lanes * L
    ones = ((1 << total) - 1) // ((1 << L) - 1)
    H = ones << k
    mask = (1 << total) - 1
    lowmask = (1 << k) - 1
    return L, ones, H, mask, lowmask


def _lane_max(dp, cand, H, k, lowmask):
    """Lane-wise max. Guards of cand/dp are 0, so `cand & ~H` is cand.
    Spread: (t >> k) * lowmask fills each winning lane's value bits
    (copies cannot overlap: lane i's copy spans [i*L, i*L+k-1], lane
    i+1's starts at (i+1)*L = i*L+k+1)."""
    t = ((dp | H) - cand) & H
    sel = (t >> k) * lowmask
    return cand ^ ((dp ^ cand) & sel)


def _lane_min(dp, cand, H, k, lowmask):
    """Lane-wise min (same guard-bit trick, roles swapped)."""
    t = ((dp | H) - cand) & H
    sel = (t >> k) * lowmask
    return dp ^ ((dp ^ cand) & sel)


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
        dp = _lane_max(dp, cand, H, k, lowmask)
    return (dp >> (W * L)) & ((1 << k) - 1)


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
        dp = _lane_min(dp, cand, H, k, lowmask)
    # lanes with dp <= W: compare C = W*ones against dp (W, not W+1:
    # sentinel lanes hold exactly W+1 and must NOT count as feasible).
    C = W * ones
    t = ((C | H) - dp) & H
    return (t.bit_length() - 1 - k) // L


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


def weight_class_prune(ws, vs, W):
    """Exact: in any feasible solution at most W//w items of weight w can
    appear, so per weight class only the top W//w values can matter."""
    buckets = [[] for _ in range(W + 1)]
    for w, v in zip(ws, vs):
        buckets[w].append(v)
    ws2, vs2, _, _ = prune_buckets(buckets, W)
    return ws2, vs2


def meet_in_the_middle_small(ws, vs, W):
    """Tuple MITM (v1's shape): fastest at small n, where the packed
    version's fixed overhead dominates."""
    n = len(ws)
    h = n // 2

    def enum(pw, pv):
        sums = [(0, 0)]
        for wt, v in zip(pw, pv):
            sums += [(w + wt, val + v) for w, val in sums if w + wt <= W]
        return sums

    r = enum(ws[h:], vs[h:])
    r.sort()
    prw = []
    prv = []
    best = -1
    for w, v in r:
        if v > best:
            best = v
            prw.append(w)
            prv.append(v)
    ans = 0
    for w, v in enum(ws[:h], vs[:h]):
        i = bisect.bisect_right(prw, W - w) - 1
        if i >= 0:
            tot = v + prv[i]
            if tot > ans:
                ans = tot
    return ans


def meet_in_the_middle(ws, vs, W):
    """Exact for n <= ~34. Subsets packed into one int each: weight in the
    high 64 bits, value in the low 64 (sums stay below 2**64 in both
    fields: n<=34, w<=1e12, v<=1e9, so no carry ever crosses fields).
    Packed ints sort by weight first, so sorting/pruning/bisecting all
    run on plain ints (C speed). Filter `s < lim` (lim precomputed per
    item) is exactly `weight(s+d) <= W`."""
    M64 = (1 << 64) - 1
    LIMW = (W + 1) << 64
    n = len(ws)
    h = n // 2

    def enum_part(pw, pv):
        sums = [0]
        for wt, v in zip(pw, pv):
            d = (wt << 64) | v
            lim = LIMW - d
            sums += [s + d for s in sums if s < lim]
        return sums

    r = enum_part(ws[h:], vs[h:])
    r.sort()
    pr = []
    best = -1
    for s in r:
        v = s & M64
        if v > best:
            best = v
            pr.append(s)
    rw = [s >> 64 for s in pr]
    rv = [s & M64 for s in pr]
    ans = 0
    for s in enum_part(ws[:h], vs[:h]):
        w = s >> 64
        v = s & M64
        i = bisect.bisect_right(rw, W - w) - 1
        if i >= 0:
            tot = v + rv[i]
            if tot > ans:
                ans = tot
    return ans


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


def solve_case(ws, vs, tw, tv, W):
    n = len(ws)
    if n == 0:
        return 0
    if tw <= W:
        return tv
    if n == 1:
        return vs[0]
    # Weight-class prune: big win when many items share weights and W small.
    if n > 500 and W <= 200:
        ws, vs = weight_class_prune(ws, vs, W)
        n = len(ws)
        tw = sum(ws)
        tv = sum(vs)
        if tw <= W:
            return tv
    # Lagrangian core reduction when the DP/MITM work is large enough to
    # be worth the O(n) exact pass.
    vin = 0
    win = 0
    L = 0
    cap_work = n * (W + 1)
    val_work = n * (tv + 1)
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
    # Dispatch on calibrated time estimates (microseconds, measured on
    # this VM): SWAR ~ 11 bigint ops/item, each ~max(0.07, bytes/7000) us;
    # MITM ~ 2**(n/2) * 1.1 us (unpruned upper bound; weight pruning only
    # makes it faster). Tuple MITM wins at small n, packed MITM at n > 20.
    k_cap = tv.bit_length() + 1
    cap_bytes = (W + 1) * k_cap / 8
    k_val = (W + 1 + tw).bit_length() + 1
    val_bytes = (tv + 1) * k_val / 8
    op_cap = 0.07 if cap_bytes < 490 else cap_bytes / 7000
    op_val = 0.07 if val_bytes < 490 else val_bytes / 7000
    cap_cost = 2 + n * 11 * op_cap
    val_cost = 2 + n * 11 * op_val
    mitm_cost = (1 << (n // 2)) * 1.1 + 2 if n <= 34 else None
    costs = [(cap_cost, 0), (val_cost, 1)]
    if mitm_cost is not None:
        costs.append((mitm_cost, 2))
    costs.sort()
    method = costs[0][1]
    if method == 0:
        ans = swar_capacity(ws, vs, W, tv)
    elif method == 1:
        ans = swar_value(ws, vs, W, tv, tw)
    elif method == 2:
        ans = meet_in_the_middle(ws, vs, W) if n > 20 else meet_in_the_middle_small(ws, vs, W)
    else:
        ans = frontier(ws, vs, W)
    return max(L, vin + ans)


def solve_bytes(data):
    nums = list(map(int, data.split()))
    if not nums:
        return []
    t = nums[0]
    i = 1
    out = []
    for _ in range(t):
        n = nums[i]
        W = nums[i + 1]
        i += 2
        end = i + 2 * n
        if n > 500 and W <= 200:
            # Big-n, tiny-W case (f08 shape): scan straight into weight
            # buckets, prune per class, then solve. Skips building ws/vs
            # and the prune's regrouping pass.
            buckets = [[] for _ in range(W + 1)]
            for k in range(i, end, 2):
                w = nums[k]
                v = nums[k + 1]
                if w <= W and v > 0:
                    buckets[w].append(v)
            i = end
            ws, vs, tw, tv = prune_buckets(buckets, W)
            out.append(str(tv if tw <= W else solve_case(ws, vs, tw, tv, W)))
            continue
        ws = []
        vs = []
        tw = 0
        tv = 0
        for k in range(i, end, 2):
            w = nums[k]
            v = nums[k + 1]
            if w <= W and v > 0:
                ws.append(w)
                vs.append(v)
                tw += w
                tv += v
        i = end
        out.append(str(solve_case(ws, vs, tw, tv, W)))
    return out


def main(argv):
    in_path = argv[1] if len(argv) > 1 else None
    out_path = argv[2] if len(argv) > 2 else None
    if in_path is None:
        names = os.listdir("/input")
        in_path = os.path.join("/input", names[0])
        stem = os.path.splitext(names[0])[0]
        out_path = os.path.join("/output", stem + ".out")
    with open(in_path, "rb") as f:
        data = f.read()
    answers = solve_bytes(data)
    text = "\n".join(answers)
    if text:
        text += "\n"
    if out_path is None:
        sys.stdout.write(text)
    else:
        with open(out_path, "w") as f:
            f.write(text)


if __name__ == "__main__":
    main(sys.argv)
