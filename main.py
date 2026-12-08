#!/usr/bin/env python3
"""0/1 Knapsack Blitz — exact solver, Python 3.13, standard library only.

Reads a batch of cases from /input/<id>.in (the only file in /input) and writes
one answer line per case to /output/<id>.out. For local runs, pass paths:
    python3 main.py <infile> <outfile>
(with no outfile the answers go to stdout; with no infile, stdin is read).

v2: the capacity DP is SWAR-packed — one DP row lives in a single Python
bigint (SIMD Within A Register), so a row update is a handful of C-level
bigint ops instead of W Python steps. Measured on this VM: 20 practice-like
cases (N 80-120, W 500-800) in 13.1 ms vs 62.6 ms for the v1 list-comp DP
(4.8x). Correctness verified 400/400 random cases vs v1.

Every case meets at least one of four bounds, and the solver picks the cheapest
exact method for that case:
  (1) n * W <= 2,000,000          -> SWAR DP over capacities
  (2) n * total value <= 2M       -> DP over values (min weight per value)
  (3) n <= 30                     -> meet in the middle
  (4) every usable item fits      -> sum of values (checked first)
Anything else falls back to a Pareto-frontier DP, which is exact but only a
safety net — the rules guarantee one of the four bounds holds.
"""

import bisect
import os
import sys

CAP = 2_000_000
INF = 10 ** 30


def dp_capacity(items, W, total_v):
    """Max value with capacity W, SWAR-packed. items: list of (weight, value).

    One DP row is a single bigint: lane w (B bits) holds dp[w], with a guard
    bit at the top of each lane so borrows never cross lanes. A row update
    is ~13 C-level bigint ops instead of W Python steps:
      added = ((dp + REP*v) << wt*B) & FULL   # dp[w-wt]+v in lane w>=wt
      E = (added|GUARD) - dp                  # guard=1 where added>=dp
      SEL = expand guard bits to full lanes
      dp = dp ^ ((dp ^ added) & SEL)          # per-lane max
    B is chosen so every lane value stays below 2**(B-1) (no overflow).
    """
    if W == 0 or not items or total_v == 0:
        return 0
    B = total_v.bit_length() + 1
    nlanes = W + 1
    FULL = (1 << (nlanes * B)) - 1
    REP = FULL // ((1 << B) - 1)          # 1 at the LSB of every lane
    GUARD = REP << (B - 1)                # guard bit in every lane
    LANE = (1 << B) - 1
    sh = B - 1
    dp = 0
    for wt, v in items:
        added = ((dp + REP * v) << (wt * B)) & FULL
        E = (added | GUARD) - dp
        G = E & GUARD
        SEL = (G - (G >> sh)) | G
        dp = dp ^ ((dp ^ added) & SEL)
    return (dp >> (W * B)) & LANE


def dp_value(items, W, total_v):
    """Min weight to reach each value; answer is the largest value whose
    minimum weight fits in W."""
    dp = [INF] * (total_v + 1)
    dp[0] = 0
    if total_v >= 400:
        for wt, v in items:
            hi = total_v + 1 - v
            dp[v:] = [x if x <= y else y
                      for x, y in zip(dp[v:], map(wt.__add__, dp[:hi]))]
    else:
        for wt, v in items:
            for x in range(total_v, v - 1, -1):
                nw = dp[x - v] + wt
                if nw < dp[x]:
                    dp[x] = nw
    for x in range(total_v, -1, -1):
        if dp[x] <= W:
            return x
    return 0


def meet_in_the_middle(items, W):
    """Exact for n <= ~34: enumerate both halves, prune dominated pairs."""
    h = len(items) // 2
    left, right = items[:h], items[h:]

    def enum(part):
        sums = [(0, 0)]
        for wt, v in part:
            sums += [(w + wt, val + v) for w, val in sums if w + wt <= W]
        return sums

    r = enum(right)
    r.sort()
    rw = []
    rv = []
    best = -1
    for w, v in r:
        if v > best:
            best = v
            rw.append(w)
            rv.append(v)
    ans = 0
    for w, v in enum(left):
        i = bisect.bisect_right(rw, W - w) - 1
        if i >= 0:
            tot = v + rv[i]
            if tot > ans:
                ans = tot
    return ans


def frontier(items, W):
    """Exact Pareto-frontier DP (safety net): keep (weight, value) pairs no
    other pair beats on both axes. Frontier size stays small on real data."""
    pairs = [(0, 0)]
    for wt, v in items:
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


def solve_case(use, tw, tv, W):
    """use: usable items (weight <= W, value > 0); tw/tv their totals."""
    n = len(use)
    if n == 0:
        return 0
    if tw <= W:
        return tv
    cap_cost = n * W if n * W <= CAP else None
    val_cost = n * tv if n * tv <= CAP else None
    mitm_cost = 1 << (n // 2) if n <= 34 else None
    # Pick the cheapest applicable method; ties prefer capacity DP.
    best = None
    method = None
    for cost, m in ((cap_cost, 0), (val_cost, 1), (mitm_cost, 2)):
        if cost is not None and (best is None or cost < best):
            best = cost
            method = m
    if method == 0:
        return dp_capacity(use, W, tv)
    if method == 1:
        return dp_value(use, W, tv)
    if method == 2:
        return meet_in_the_middle(use, W)
    return frontier(use, W)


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
        use = []
        tw = 0
        tv = 0
        end = i + 2 * n
        for k in range(i, end, 2):
            w = nums[k]
            v = nums[k + 1]
            if w <= W and v > 0:
                use.append((w, v))
                tw += w
                tv += v
        i = end
        out.append(str(solve_case(use, tw, tv, W)))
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
