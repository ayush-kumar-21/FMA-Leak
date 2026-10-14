# diffprivlib Laplace: outputs at input 0 that input 1 cannot produce

20000 draws per row, seed 20261016. Shares are lower bounds (a superset test of the neighbour's support); 95% Wilson intervals.

| epsilon | variant | arithmetic | impossible at the neighbour | 95% interval | note |
|---|---|---|---|---|---|
| 1.0 | diffprivlib 0.6.6 (numpy 2.5.4) | separate ufuncs | 7023/20000 = 35.1% | 34.5% to 35.8% | port matches it on 20000/20000 draws |
| 1.0 | python libm port | separate operations | 6954/20000 = 34.8% | 34.1% to 35.4% |  |
| 1.0 | C, libm log/cos, contraction off | noise sum not fused, final op not fused | 6955/20000 = 34.8% | 34.1% to 35.4% |  |
| 1.0 | C, libm log/cos, contraction on | noise sum fused, final op not fused | 8554/20000 = 42.8% | 42.1% to 43.5% |  |
| 1.0 | C, correctly rounded log/cos, contraction off | noise sum not fused, final op not fused | 6954/20000 = 34.8% | 34.1% to 35.4% |  |
| 1.0 | C, correctly rounded log/cos, contraction on | noise sum fused, final op not fused | 8556/20000 = 42.8% | 42.1% to 43.5% |  |
| 0.1 | diffprivlib 0.6.6 (numpy 2.5.4) | separate ufuncs | 1433/20000 = 7.2% | 6.8% to 7.5% | port matches it on 20000/20000 draws |
| 0.1 | python libm port | separate operations | 1462/20000 = 7.3% | 7.0% to 7.7% |  |
| 0.1 | C, libm log/cos, contraction off | noise sum not fused, final op not fused | 1468/20000 = 7.3% | 7.0% to 7.7% |  |
| 0.1 | C, libm log/cos, contraction on | noise sum fused, final op fused | 980/20000 = 4.9% | 4.6% to 5.2% | a fused final op widens the neighbour's support, so this bound is weaker |
| 0.1 | C, correctly rounded log/cos, contraction off | noise sum not fused, final op not fused | 1468/20000 = 7.3% | 7.0% to 7.7% |  |
| 0.1 | C, correctly rounded log/cos, contraction on | noise sum fused, final op fused | 983/20000 = 4.9% | 4.6% to 5.2% | a fused final op widens the neighbour's support, so this bound is weaker |

## The snapping oracle's precondition

Draws ordered by u1, output buckets of width 2^-8: a bucket's preimage is 16 separate runs at the median (max 140); only 56 of 2023 buckets are one contiguous run. For snapping it is always 1.
