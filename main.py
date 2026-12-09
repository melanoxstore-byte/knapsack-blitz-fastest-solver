#!/usr/bin/env python3
"""Knapsack Blitz v8: tiny stub, lazy core/heavy, fast exit."""
import os
import sys

_bisect = None


def _mitm(ws, vs, W):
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
        # os._exit(0) below skips stdio flush: flush explicitly or the
        # stdout answer is lost (buffered when redirected to a file/pipe).
        sys.stdout.flush()
    else:
        with open(out_path, "w") as f:
            f.write(text)


if __name__ == "__main__":
    main(sys.argv)
    # Skip interpreter shutdown (Py_Finalize teardown ~4-5 ms CPU per
    # process, counted by the board): output is already written and the
    # file closed / stdout flushed above, so nothing is lost.
    os._exit(0)
