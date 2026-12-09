#!/usr/bin/env python3
"""0/1 Knapsack Blitz v6 — tiny stub, heavy solver imported lazily.

v6 splits v5's monolith the rest of the way: this file only parses, answers
the all-fit and tiny (n <= 16) cases inline, and imports solver.py — which
holds the Lagrangian core, both SWAR DPs, the packed MITM and the Pareto
frontier — only when some case actually needs it. No dev example needs it,
so dev-board runs pay only this file's compile (~0.5 ms) plus the tiny
cases' solve. Answers are identical to v5 (same algorithms, same dispatch;
the stub's inline paths are exact: all-fit via C slice sums, tuple MITM).
"""
import bisect
import os
import sys


def _mitm(ws, vs, W):
    """Tuple MITM, exact for small n (see solver.py for the packed one)."""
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


def solve_bytes(data):
    nums = list(map(int, data.split()))
    if not nums:
        return []
    t = nums[0]
    i = 1
    out = []
    solver = None
    for _ in range(t):
        n = nums[i]
        W = nums[i + 1]
        i += 2
        end = i + 2 * n
        # All-fit, C-level (exact: weights >= 1, so no item can weigh
        # more than W when the weight sum fits; zero values add 0).
        if sum(nums[i:end:2]) <= W:
            out.append(str(sum(nums[i + 1:end:2])))
            i = end
            continue
        if n <= 16:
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
            out.append(str(tv if tw <= W else _mitm(ws, vs, W)))
            i = end
            continue
        # Hard case: import the heavy solver once, then delegate.
        if solver is None:
            if "solver" not in sys.modules:
                _here = os.path.dirname(os.path.abspath(__file__))
                if _here not in sys.path:
                    sys.path.insert(0, _here)
            import solver as solver
        out.append(str(solver.solve_one(nums, i, n, W)))
        i = end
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
