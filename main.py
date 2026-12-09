#!/usr/bin/env python3
"""0/1 Knapsack Blitz v7 — tiny stub, core imported lazily, heavy lazily after it.

v7 splits v6's solver.py in two: core.py (Lagrangian core + capacity SWAR +
dispatch) is imported only for hard cases, and heavy.py (value SWAR, packed
MITM, frontier) only when the dispatch actually picks one of those. The
dispatch is recalibrated from measured times (SWAR-capacity beats packed
MITM ~2x on small cores, so MITM no longer wins them). The tiny-case path
(n <= 16) is inlined without closures and uses the manual append loop
(fastest for n <= 16); the hard-case filter in core.solve_one iterates
zip() over two C-level slices (measured faster than the index loop on
large cases: f04 -0.46 ms, f03 case 3 -0.47 ms). A comprehension +
zip(*pairs) filter was measured and REJECTED: it wins only when few items
pass the filter (f04), but loses when many pass (f03 case 3, +1.04 ms)
and on tiny cases (f02, +0.03 ms / 50 cases).
Answers are identical to v6 (same algorithms, same dispatch outcomes on
every measured file except the small-core MITM->SWAR flips, which are
exact either way).
"""
import os
import sys

_bisect = None


def _mitm(ws, vs, W):
    """Tuple MITM, exact for small n. No closures: the left half is
    enumerated, sorted and pruned; the right half is enumerated and combined
    on the fly via bisect."""
    global _bisect
    if _bisect is None:
        import bisect as _bisect
    br = _bisect.bisect_right
    n = len(ws)
    h = n // 2
    left = [(0, 0)]
    for wt, v in zip(ws[:h], vs[:h]):
        left += [(w + wt, val + v) for w, val in left if w + wt <= W]
    left.sort()
    prw = []
    prv = []
    best = -1
    for w, v in left:
        if v > best:
            best = v
            prw.append(w)
            prv.append(v)
    right = [(0, 0)]
    for wt, v in zip(ws[h:], vs[h:]):
        right += [(w + wt, val + v) for w, val in right if w + wt <= W]
    ans = 0
    for w, v in right:
        i = br(prw, W - w) - 1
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
    core = None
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
        # Hard case: import the core solver once, then delegate.
        if core is None:
            if "core" not in sys.modules:
                _here = os.path.dirname(os.path.abspath(__file__))
                if _here not in sys.path:
                    sys.path.insert(0, _here)
            import core as core
        out.append(str(core.solve_one(nums, i, n, W)))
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
