# dp-bound pass: verdicts on src/snapping.c

clang `clang version 23.1.3 (https://github.com/msys2/MINGW-packages 067886dba977a6b4c97dfedfb25286b5eda55620)`

## snap_pre

| -O level | -ffp-contract=off | -ffp-contract=on | -ffp-contract=fast |
|---|---|---|---|
| `-O0` | clean | note:contraction | note:contraction |
| `-O1` | clean | note:contraction | note:contraction |
| `-O2` | clean | note:contraction | note:contraction |
| `-O3` | clean | note:contraction | note:contraction |
| `-Ofast` | error:reassociation | error:reassociation, note:contraction | error:reassociation |

## snap_sum

| -O level | -ffp-contract=off | -ffp-contract=on | -ffp-contract=fast |
|---|---|---|---|
| `-O0` | clean | clean | clean |
| `-O1` | clean | clean | note:contraction |
| `-O2` | clean | clean | note:contraction |
| `-O3` | clean | clean | note:contraction |
| `-Ofast` | error:reassociation | error:reassociation | error:reassociation |

