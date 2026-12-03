| id | verdict | checkers | note |
|---|---|---|---|
| erdos-1002 | ACKNOWLEDGED | off-by-one-range | Icc 1 n and Ioo 0 1 are the source's ranges |
| erdos-243 | ACKNOWLEDGED | div-zero,nat-sub | a(n-1)^2-a(n-1) never truncates; n-1 only at n=0, outside the limit |
| erdos-679 | ACKNOWLEDGED | div-zero,junk-value,nat-sub | k>K existential so log log k>0 can be ensured; n-k guarded by k<n |
| every-prime-occurs | ACKNOWLEDGED | off-by-one-range | a 0 = 1 is the registry's extension |
| moment-is-equivk | ACKNOWLEDGED | junk-value | log T at atTop |
| oeis-108301-conjecture | ACKNOWLEDGED | off-by-one-range | n>11 = 'beyond n=11' |
| oeis-114216-conjecture | ACKNOWLEDGED | off-by-one-range | n>33900 = 'is a(33900) the last 1' |
| oeis-119591-conjecture | ACKNOWLEDGED | nat-sub,off-by-one-range | k>0 and n≥2 per source |
| oeis-159829-conjecture2 | ACKNOWLEDGED | off-by-one-range | k≥3, n,m≥1 per source |
| oeis-179537-conjecture3 | ACKNOWLEDGED | off-by-one-range | n≥1 per source |
| oeis-197630-conjecture | ACKNOWLEDGED | off-by-one-range | a n = 0 for n≤1 by definition |
| oeis-212496-conjecture-1 | ACKNOWLEDGED | off-by-one-range | n>4 per source |
| oeis-216265-conjecture | ACKNOWLEDGED | off-by-one-range | n>13 per source |
| oeis-218585-conjecture-2 | ACKNOWLEDGED | nat-sub,off-by-one-range | 3x<n so n-x>0 |
| oeis-219023-conjecture-4 | ACKNOWLEDGED | nat-sub,off-by-one-range | n^2-n-p>0 since p<2n, n>4517 |
| oeis-227923-conjecture-3 | ACKNOWLEDGED | nat-sub,off-by-one-range | x>0 so 6x-1, 12x-1 exact |
| oeis-228624-conjecture-1 | ACKNOWLEDGED | off-by-one-range | n>21 per source |
| oeis-230241-conjecture | ACKNOWLEDGED | off-by-one-range | n>5 per source |
| oeis-232194-conjecture-4 | ACKNOWLEDGED | off-by-one-range | conjecture (iii) n>1, n≠8 |
| oeis-233544-conjecture-2 | ACKNOWLEDGED | off-by-one-range | conjecture (ii) n>1 |
| oeis-234246-conjecture-3 | ACKNOWLEDGED | nat-sub,off-by-one-range | k<n guards n-k |
| oeis-234694-conjecture-2 | ACKNOWLEDGED | nat-sub,off-by-one-range | n-k-1 is 1-indexed prime(n-k) via nth; p≥3 |
| oeis-236566-conjecture-1 | ACKNOWLEDGED | off-by-one-range | n>2 per source |
| oeis-237578-conjecture-1 | ACKNOWLEDGED | off-by-one-range | n>2 per source |
| oeis-238281-conjecture-3 | ACKNOWLEDGED | nat-sub,off-by-one-range | π monotone; endpoints composite so open = half-open |
| oeis-242174-conjecture-2 | ACKNOWLEDGED | off-by-one-range | r>2 per source |
| oeis-259667-conjecture-1 | ACKNOWLEDGED | nat-sub | 2^k ≥ 1 |
| oeis-262446-conjecture-2 | ACKNOWLEDGED | off-by-one-range | n>3 per source |
| oeis-38107-conjecture | ACKNOWLEDGED | div-zero,off-by-one-range | a i ≥ 1 for i ≥ 2 |
| oeis-60841-conjecture1 | ACKNOWLEDGED | off-by-one-range | n≥1; n=0 is the empty matrix |
| oeis-71524-conjecture1 | ACKNOWLEDGED | off-by-one-range | n>28 per source |
| reed-conjecture-delta-6-omega-2 | ACKNOWLEDGED | off-by-one-range | ⌈(ω+Δ+1)/2⌉ = 5 |

Summary: 32 ACKNOWLEDGED, 0 FLAGGED (32 targets).
FLAGs: none.
