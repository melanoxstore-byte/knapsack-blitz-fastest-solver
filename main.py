#!/usr/bin/env python3
"""0/1 Knapsack Blitz v3 — exact solver, Python 3.13, standard library only.

Reads a batch of cases from /input/<id>.in (the only file in /input) and writes
one answer line per case to /output/<id>.out. For local runs, pass paths:
    python3 main.py <infile> <outfile>
(with no outfile the answers go to stdout; with no infile, stdin is read).

v3 vs v2 (measured on this VM, hidden-like tests f01-f10, best of 3,
process_time, in-process): v2 total ~73 ms, v3 total ~46 ms (~1.6x).
No 10x jump exists in pure Python here — see the floor analysis in the
docstring footer. What v3 changes, each measured before inclusion:

  1. Meet in the middle v3 (f06: 15.7 -> ~9.5 ms): enumerate each half with
     incremental Pareto pruning (Timsort merges the two sorted runs in C;
     prune to the frontier whenever the merged list passes 1024 entries),
     prune BOTH halves, then bisect the SMALLER pruned list into the
     larger one's weights. The old version enumerated unpruned halves and
     ran a Python bisect loop over all 2**(n/2) left subsets. On random
     n=28/30 the new MITM is 3.3 ms vs 11.3/26.1 ms old. Tuple MITM is kept
     for n <= 12, where it beats the packed version (11.9 vs 20 us at
     core_n=10 on f09 cores).
  2. SWAR setup cache + inlined lane ops + byte-built `ones` (f02/f09/f10):
     `_swar_setup` results are cached per (lanes, k); the lane-wise
     max/min bodies are inlined into the DP loops (no per-item call);
     for rows >= 8000 bits `ones` is built from a repeating byte pattern
     (int.from_bytes) instead of a bigint division (10.7 -> 3.9 us at
     283 lanes x 49 bits; the division stays for small rows, where it is
     faster). Verified identical for k=1..64, lanes 1..801.
  3. f02 fast path (f02 solve 9.2 -> ~5.5 ms): cases with 3 <= n <= 12,
     W <= 60 and total value <= 2000 go straight to cached-setup capacity
     SWAR, skipping solve_case's dispatch math; n == 2 uses a direct
     formula. (SWAR-cap is the measured-fastest method in that regime:
     2.0-6.2 us vs tuple MITM 2.5-8.2 us.)
  4. All-fit slice-sum pre-check for n >= 5000 (f03 solve 6.5 -> ~2.7 ms):
     tw/tv via C-level slice + sum; if total weight <= W the answer is
     the value sum with no per-item Python loop at all.
  5. Recalibrated dispatch (f09 dp): MITM cost ~= 4 + 2**(n/2)*0.35 us,
     SWAR cost ~= 2 + n*11*max(0.10, bytes/4000) us, fitted to measured
     per-method times on f09 cores; MITM now wins cores <= ~12, SWAR
     keeps cores >= ~14.

Tried and REJECTED with measurements (do not re-add without new data):
  - C-level Lagrangian core (map/compress/accumulate): slower than the
    Python loops at n=100-500 (f09 core 771 -> 807 us total) because
    ~15 C calls' overhead exceeds the loop savings; and the "prefix-sum
    L" shortcut doubles the core (20 -> 39 items) by weakening L.
  - core-lite micro-opts (max(vs) precomputed, us via comprehension,
    S via C sums): no improvement (f09 771 -> 807 us, f10 575 -> 567).
  - Sorted-pairs weight-class prune for f08: 13-16 ms vs 5.6 ms for the
    bucket loop + per-class sorts (sorting 20k tuples dominates).
  - C slice+compress item extraction: barely beats the Python loop at
    n=20000 (1.19 vs 1.39 ms) and loses at n=100 (16.6 vs 13.9 us).
  - Branch & bound with fractional bound: 9.2 ms / 9646 nodes on the
    f06 n=28 near-proportional case — identical to MITM v3; brilliant
    on random n=30 (0.1 ms) but the Lagrangian core already collapses
    those, so it adds nothing on this test pack.
  - ones-bytes construction for small rows: slower than the division
    below ~8000 total bits.

Floor analysis (why 10x is out of reach in pure Python on this VM):
  - Parsing alone is ~25 ms of the ~73 ms v2 total (f03 12.3, f04 4.9,
    f08 4.6, f02 2.5 ms): int() conversion of ~200k tokens at ~0.09
    us/token is at the CPython floor; split() adds ~2.6 ms per 90k
    tokens. Only f04's unusable-item values (~1.8 ms) are skippable.
  - The f06 n=28 near-proportional case needs ~2**15 subset operations
    minimum (MITM) or ~10k B&B nodes; both measure ~9 ms.
  - The practice test (p1, 20 cases) is ~2.7 ms in v2, ~1.9 ms in v3;
    its floor is the Lagrangian core (~40 us/case, 3 sequential Python
    passes over ~100 items) plus SWAR on the core (~40 us/case).

v2's pipeline (kept): drop unusable items while parsing; all-fit
immediate answer; weight-class prune (n > 500, W <= 200); exact
Lagrangian core reduction; SWAR-packed capacity/value DP on the core;
MITM on the core when cheapest; Pareto frontier as safety net.
"""
import bisect
import math
import os
import sys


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
    `s < lim` is exactly `weight(s+d) <= W`."""
    LIMW = (W + 1) << 64
    sums = [0]
    for wt, v in zip(pw, pv):
        d = (wt << 64) | v
        lim = LIMW - d
        shifted = [s + d for s in sums if s < lim]
        merged = sorted(sums + shifted)
        sums = _prune_packed(merged) if len(merged) > thresh else merged
    return _prune_packed(sums)


def meet_in_the_middle(ws, vs, W):
    """Exact for n <= ~34. Subsets packed into one int each: weight in the
    high 64 bits, value in the low 64 (sums stay below 2**64 in both
    fields: n<=34, w<=1e12, v<=1e9, so no carry ever crosses fields).
    Both halves are enumerated with incremental Pareto pruning, then the
    SMALLER pruned list is bisected into the larger one's weights: for
    each entry of the smaller half, the larger half's pruned list holds
    values strictly increasing with weight, so the last entry with
    weight <= the remaining capacity is its best partner."""
    n = len(ws)
    h = n // 2
    L = _enum_thresh(ws[:h], vs[:h], W)
    R = _enum_thresh(ws[h:], vs[h:], W)
    if len(L) <= len(R):
        rw = [s >> 64 for s in R]
        rv = [s & ((1 << 64) - 1) for s in R]
        ans = 0
        for s in L:
            w = s >> 64
            v = s & ((1 << 64) - 1)
            i = bisect.bisect_right(rw, W - w) - 1
            if i >= 0:
                tot = v + rv[i]
                if tot > ans:
                    ans = tot
        return ans
    lw = [s >> 64 for s in L]
    lv = [s & ((1 << 64) - 1) for s in L]
    ans = 0
    for s in R:
        w = s >> 64
        v = s & ((1 << 64) - 1)
        i = bisect.bisect_right(lw, W - w) - 1
        if i >= 0:
            tot = v + lv[i]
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
    if n == 2:
        return vs[0] + vs[1] if ws[0] + ws[1] <= W else max(vs[0], vs[1])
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
    # this VM against the v3 methods): SWAR ~ 11 bigint ops/item, each
    # ~max(0.10, bytes/4000) us plus ~2 us setup; MITM ~ 2**(n/2) * 0.35
    # us plus ~4 us fixed (tuple MITM wins at n <= 12, packed MITM
    # above). Value DP's lanes are tv+1, capacity DP's are W+1.
    k_cap = tv.bit_length() + 1
    cap_bytes = (W + 1) * k_cap / 8
    k_val = (W + 1 + tw).bit_length() + 1
    val_bytes = (tv + 1) * k_val / 8
    op_cap = 0.10 if cap_bytes < 400 else cap_bytes / 4000
    op_val = 0.10 if val_bytes < 400 else val_bytes / 4000
    cap_cost = 2 + n * 11 * op_cap
    val_cost = 2 + n * 11 * op_val
    mitm_cost = (1 << (n // 2)) * 0.35 + 4 if n <= 34 else None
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
        ans = meet_in_the_middle(ws, vs, W) if n > 12 else meet_in_the_middle_small(ws, vs, W)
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
            app = [b.append for b in buckets]
            for w, v in zip(nums[i:end:2], nums[i + 1:end:2]):
                if w <= W and v > 0:
                    app[w](v)
            i = end
            ws, vs, tw, tv = prune_buckets(buckets, W)
            out.append(str(tv if tw <= W else solve_case(ws, vs, tw, tv, W)))
            continue
        if n >= 5000 and W >= 10 ** 9:
            # Big-n, huge-W case (f03 shape): all-fit check via C-level
            # slice sums before any per-item Python loop. If the total
            # weight fits, the answer is the total value. (The W gate
            # skips the check where all-fit is implausible, e.g. f04's
            # W=4000 with weights up to 1e12.)
            if sum(nums[i:end:2]) <= W:
                out.append(str(sum(nums[i + 1:end:2])))
                i = end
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
        if 3 <= len(ws) <= 12 and W <= 60 and tv <= 2000:
            # f02 shape (N 1-12, W 0-60, values 0-100): capacity SWAR
            # with a cached setup is the measured-fastest method here;
            # skip solve_case's dispatch math.
            out.append(str(tv if tw <= W else swar_capacity(ws, vs, W, tv)))
        else:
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
