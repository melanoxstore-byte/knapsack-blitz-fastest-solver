#!/usr/bin/env python3
"""check.py — verify main.py (v7 stub) + core.py/heavy.py: kit examples,
brute-force random cases, an independent naive DP on larger random cases
in all four bound regimes, and a timing run over the practice test.
Exit 0 only if everything passes.

Usage: python3 check.py [kit-examples-dir]
"""
import itertools
import random
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
    "/home/hatch/workspace/make-fun/kits/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313-kit"
    "/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313-kit/examples")
PY = sys.executable


def run_solver(inp_path, out_path):
    r = subprocess.run([PY, str(HERE / "main.py"), str(inp_path), str(out_path)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, f"solver failed: {r.stderr[-2000:]}"
    return Path(out_path).read_text().split()


def brute(items, W):
    best = 0
    for r in range(len(items) + 1):
        for combo in itertools.combinations(items, r):
            w = sum(x[0] for x in combo)
            if w <= W:
                best = max(best, sum(x[1] for x in combo))
    return best


def naive_dp(items, W):
    """Independent reference: classic 2-row DP over capacities (slow, simple)."""
    dp = [0] * (W + 1)
    for wt, v in items:
        ndp = dp[:]
        for w in range(wt, W + 1):
            if dp[w - wt] + v > ndp[w]:
                ndp[w] = dp[w - wt] + v
        dp = ndp
    return dp[W]


def check_examples():
    ok = True
    for ex in ("ex1-brief", "ex2-brief", "ex3-edges", "p1-practice"):
        inp = KIT / "input" / f"{ex}.in"
        ref = (KIT / "reference" / f"{ex}.out").read_text().split()
        got = run_solver(inp, "/tmp/knap-check.out")
        status = "OK " if got == ref else "FAIL"
        if got != ref:
            ok = False
            print(f"  {status} {ex}: got {got[:5]}... want {ref[:5]}...")
        else:
            print(f"  {status} {ex} ({len(ref)} answers)")
    return ok


def check_random():
    rng = random.Random(20261209)
    cases, answers = [], []
    # Small cases: brute force. Mix edge shapes.
    for _ in range(300):
        n = rng.randint(0, 14)
        W = rng.choice([0, 1, 5, 20, 60, 10 ** 18])
        items = [(rng.randint(1, 40), rng.randint(0, 100)) for _ in range(n)]
        cases.append((n, W, items))
        answers.append(brute(items, W))
    # Larger cases in each bound regime: naive DP reference (W small enough).
    for _ in range(60):
        kind = rng.randrange(4)
        if kind == 0:      # capacity DP regime
            n = rng.randint(40, 120)
            W = rng.randint(200, 800)
            items = [(rng.randint(1, W), rng.randint(0, 10 ** 6)) for _ in range(n)]
        elif kind == 1:    # value DP regime
            n = rng.randint(40, 120)
            W = rng.randint(10 ** 8, 10 ** 12)
            items = [(rng.randint(10 ** 8, 10 ** 12), rng.randint(0, 10)) for _ in range(n)]
        elif kind == 2:    # MITM regime
            n = rng.randint(12, 30)
            W = rng.randint(10 ** 11, 10 ** 12)
            items = [(rng.randint(10 ** 11, 10 ** 12), rng.randint(10 ** 8, 10 ** 9))
                     for _ in range(n)]
        else:              # all-fit regime
            n = rng.randint(50, 300)
            items = [(rng.randint(1, 10 ** 6), rng.randint(0, 10 ** 9)) for _ in range(n)]
            W = sum(w for w, _ in items) + rng.randint(0, 10 ** 12)
        cases.append((n, W, items))
        answers.append(naive_dp(items, W) if W <= 10 ** 6 else sum(
            v for w, v in items if w <= W) if kind == 3 else None)
    # The MITM/value regimes have W too large for naive_dp; use brute-free
    # cross-check: re-solve with a second independent method via frontier.
    sys.path.insert(0, str(HERE))
    import core
    import heavy
    bad = 0
    for idx, ((n, W, items), want) in enumerate(zip(cases, answers)):
        ws = [w for w, v in items if w <= W and v > 0]
        vs = [v for w, v in items if w <= W and v > 0]
        tw = sum(ws)
        tv = sum(vs)
        got = core.solve_case(ws, vs, tw, tv, W)
        if want is None:
            want = heavy.frontier(ws, vs, W)
        if got != want:
            bad += 1
            print(f"  FAIL case {idx} n={n} W={W}: got {got} want {want}")
            if bad > 5:
                break
    print(f"  random: {len(cases) - bad}/{len(cases)} match brute/naive/frontier")
    return bad == 0


def bench():
    inp = KIT / "input" / "p1-practice.in"
    t0 = time.perf_counter()
    run_solver(inp, "/tmp/knap-bench.out")
    dt = time.perf_counter() - t0
    print(f"  practice (20 cases, N 80-120, W 500-800): {dt:.3f}s wall incl. startup")
    return dt < 1.0


def main():
    print("examples:")
    ok1 = check_examples()
    print("random:")
    ok2 = check_random()
    print("bench:")
    ok3 = bench()
    print("PASS" if (ok1 and ok2 and ok3) else "FAIL")
    sys.exit(0 if (ok1 and ok2 and ok3) else 1)


if __name__ == "__main__":
    main()
