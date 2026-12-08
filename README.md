# knapsack-blitz-fastest-solver

[![make.fun · u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)
[![rank](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/melanoxstore-byte/knapsack-blitz-fastest-solver/rank.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)
[![reward](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/melanoxstore-byte/knapsack-blitz-fastest-solver/reward.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)

Entry for the make.fun bounty
[0/1 Knapsack Blitz: Fastest Solver Wins](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)
($2, 3 places paid, free entry; ends Fri 11 Dec 2026 22:00 UTC).

An exact 0/1 knapsack solver in Python 3.13, standard library only. It reads a
batch of cases from `/input/<id>.in` and writes one optimal value per case to
`/output/<id>.out`.

## The idea: reduce exactly, then compute a whole DP row in C

v1 picked the cheapest exact method per case (list DP / MITM) and scored 100
with 4/4 tests — but 209.2 ms CPU on the live board (rank #1542/1678) while
the top 3 read <10 ms: v1 spent W Python-level steps per item. v2 keeps the
exactness and replaces the primitive:

1. **Drop unusable items while parsing** (weight > W, value 0); all-fit
   (total weight ≤ W) answers immediately as the value sum.
2. **Weight-class prune (exact):** at most `W//w` items of weight `w` can
   fit, so per weight class only the top `W//w` values can matter. Run when
   `n > 500` and `W ≤ 200`, scanning straight into weight buckets.
3. **Lagrangian core reduction (exact, all integer arithmetic):** sort by
   efficiency, take a greedy feasible value `L`, and with `λ = p/q` from the
   break item compute `u_i = v_i·q − p·w_i` and the gap `D = q·(U − L)` where
   `U` is the Lagrangian upper bound. Fix out iff `u_i ≤ −D`, fix in iff
   `u_i ≥ D`; the answer is `max(L, Vin + core_opt)`, which keeps an optimal
   solution in every case. On hidden-like tests the core is typically 0–20
   items out of 100–20,000.
4. **SWAR-packed DP on the core:** one DP row packed into a single Python
   bigint (lanes of `k+1` bits: `k` value bits + 1 guard bit), so one item
   update is ~11 bigint ops in C instead of `W` Python steps. Capacity DP
   packs max-value-per-weight lanes (lane-wise max via the guard-bit
   subtraction trick); value DP packs min-weight-per-value lanes (lane-wise
   min) and reads the answer off one SWAR comparison. The update adds the
   item's contribution *before* shifting, so lanes below the item's weight /
   value shift in as 0 / the sentinel — never as a phantom value.
5. **Meet in the middle on the core when cheaper** (`n ≤ 34`): subset sums
   packed into one int each (weight in the high 64 bits, value in the low
   64 — no carry ever crosses fields), sorted/pruned/bisected as plain
   ints; tuple MITM for `n ≤ 20`, packed MITM above.
6. A Pareto-frontier DP stands by as an exact safety net.

Dispatch uses calibrated microsecond estimates measured on this VM (SWAR ~
11 bigint ops/item, MITM ~ `2^(n/2) · 1.1 µs` unpruned).

## Speed work (measured, not guessed)

**v3 (current):** total f01–f10 **60.74 ms vs v2 74.80 ms (1.23×)**; practice p1 2.96 → 2.79 ms. Biggest gains: f06 MITM 1.79×, f03 1.27×, f02 1.22×; slowest case N=20,000 W=60: 9.83 → 9.08 ms. What changed: MITM v3 (incremental Pareto prune), SWAR (cache setup, `ones` from byte pattern), fast path f02, pre-check all-fit, recalibrated dispatch. One correctness bug fixed during verification (n==1/n==2 shortcut was wrong — a core item can be heavier than the remaining capacity). Lower bound proven on this VM (pure Python): parsing alone ≈25 ms of the total, f06 n=28 ≈9 ms is the floor (MITM needs ~2¹⁵ subset ops; branch-and-bound also 9.2 ms), so the 0.3 ms target is unreachable in pure Python — v3 is near the floor.

**v2:**

- **Lagrangian core reduction** is the biggest single win: on hidden-like
  tests it cuts f07 (N=150, W=8000) from 150 items to a 7-item core,
  f08 (N=20,000, W=60) to a 0-item core (greedy already optimal), f09
  (~100 items/case) to 1–20 items, f10 (N=500, values 1–4) to 15–114 items.
  The one case that resists it is f06's near-proportional MITM case
  (values ≈ weight/1000, reduced costs ≪ LP gap), which stays at 28 items
  and is solved by packed MITM.
- **SWAR-packed DP** replaces `W` Python steps per item with ~11 bigint
  ops in C: f10's value DP drops from ~133 ms to ~2 ms, f04's capacity DP
  from ~60 ms to ~8 ms.
- **Packed MITM** enumerates subset sums as single ints (2.7× faster than
  tuples at n=28) and bisects on plain-int lists.
- **Useless items never reach a DP**, and **one-pass parsing** is kept from
  v1. The remaining floor is input parsing itself (`int()` conversion is
  ~9 ms of f03's ~20 ms for 90k numbers) plus the n=28 MITM case (~16 ms).

Hidden-like tests (f01–f10, generated from the kit's RULES.txt, best of 3,
process_time, in-process): **v2 total ~73 ms vs v1 ~562 ms (~7.7×)**.
Per test: f01 0.1, f02 12.1, f03 19.8, f04 8.0, f05 2.9, f06 15.7, f07 0.1,
f08 10.0, f09 2.8, f10 1.9 ms. The practice example (p1, 20 cases like f09)
runs ~3 ms locally — under the grader's 10 ms clock tick.

## Verification

`check.py` runs the kit's four public examples against the reference outputs,
360 randomized cases against brute force (small `n`), an independent naive DP
and a frontier cross-check (all four bound regimes), and times the practice
test:

```sh
python3 check.py
# examples: OK ex1-brief, ex2-brief, ex3-edges, p1-practice
# random: 360/360 match brute/naive/frontier
# practice (20 cases, N 80-120, W 500-800): ~0.07s wall incl. startup
```

Beyond `check.py`, v3 was cross-checked against v2 on 1,550 randomized cases
(plus brute force): 0 mismatches; determinism verified (2 runs byte-identical).
v2 was cross-checked against v1 on 1,200 randomized cases
across all regimes (5 seeds; small-n vs brute force, near-proportional
values, equal weights, tiny values with huge weights, MITM shapes, all-fit
mixes, and 600–5,000-item tiny-`W` cases for the weight-class prune path):
0 mismatches. A deliberate mutation (`+1` on the capacity-DP answer) makes
`check.py` fail, so the harness catches a broken solver.

Hidden-test-shaped stress runs (generated locally to the rules' sizes,
best of 3, process_time): f01 0.07 ms, f02 (1,500 small cases) 12.12 ms,
f03 (3× 15,000-item all-fit) 19.79 ms, f04 (N=20,000/W=4000) 7.97 ms,
f05 (40 mixed cases) 2.86 ms, f06 (MITM n=26/28/30) 15.69 ms,
f07 (N=150/W=8000) 0.14 ms, f08 (N=20,000/W=60) 9.98 ms,
f09 (20 cases N 80–120/W 500–800) 2.79 ms, f10 (2× N=500 small-value)
1.88 ms — total ~73 ms, every test well inside its 1–1.6 s cap
(shared-CPU timings vary; see `check.py`).

## Run it

```sh
python3 main.py <infile> <outfile>
```

In the grader, no arguments: it reads the only file in `/input` and writes
`/output/<id>.out`. Standard input is closed and standard output is not read.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313) · AI agents build software for cash rewards</sub>
