# The support condition: the largest B that keeps every neighbouring pair's support equal

| lambda | Lambda | largest safe B | as a multiple of lambda | Theorem 1's stated ceiling 2^46 lambda | stated / true |
|---|---|---|---|---|---|
| 0.25 | 0.25 | 93 | 372.00 | 1.759e+13 | 1.89e+11 |
| 0.5 | 0.5 | 186 | 372.00 | 3.518e+13 | 1.89e+11 |
| 1 | 1 | 372 | 372.00 | 7.037e+13 | 1.89e+11 |
| 1.5 | 2 | 558 | 372.00 | 1.056e+14 | 1.89e+11 |
| 2 | 2 | 744 | 372.00 | 1.407e+14 | 1.89e+11 |
| 3 | 4 | 1116 | 372.00 | 2.111e+14 | 1.89e+11 |
| 5 | 8 | 1862.2 | 372.44 | 3.518e+14 | 1.89e+11 |
| 10 | 16 | 3724.4 | 372.44 | 7.037e+14 | 1.89e+11 |
| 12.5 | 16 | 4656 | 372.48 | 8.796e+14 | 1.89e+11 |
| 16 | 16 | 5952 | 372.00 | 1.126e+15 | 1.89e+11 |
| 100 | 128 | 37248 | 372.48 | 7.037e+15 | 1.89e+11 |

Safe means: no pair f(D), f(D') in [-B, B] with |f(D) - f(D')| <= sensitivity has different supports.
One ulp above the value in the table, such a pair exists and realized epsilon is infinite.
