# Top-level targets. `make test` runs the Phase 1 reference implementation's
# unit tests; `make probe` reruns the day-0 findings in experiments/00_probe.
#
# Requires MPFR (assumption #2's correctly-rounded LN):
#   Debian/Ubuntu  apt-get install libmpfr-dev
#   macOS          brew install mpfr
#   MSYS2          pacman -S mingw-w64-x86_64-mpfr
GCC ?= gcc
PY  ?= python3
OUT ?= .build

# Windows will not execute an extension-less file. $(OS) is not reliably
# inherited by MSYS2 make, so fall back to uname, whose Windows variants
# (MINGW64_NT-..., MSYS_NT-..., CYGWIN_NT-...) all carry _NT.
ifeq ($(OS),Windows_NT)
EXE := .exe
else ifneq ($(findstring _NT,$(shell uname -s)),)
EXE := .exe
else
EXE :=
endif

# Shared-library suffix, for the Phase 2 oracle's ctypes bridge.
UNAME_S := $(shell uname -s)
ifneq ($(findstring _NT,$(UNAME_S)),)
SO := .dll
else ifeq ($(UNAME_S),Darwin)
SO := .dylib
else
SO := .so
endif

CF   := -O2 -Wall -Wextra -Isrc -Itests
LIBS := -lmpfr -lgmp -lm

# ORACLE_CF: the configuration under test. The whole point of the oracle is that
# this varies -- contraction on/off, -march, -O level, x87, fast-math -- while
# the measurement code does not change at all.
ORACLE_CF ?= -O2 -march=x86-64-v3

all: test probe oracle

$(OUT):
	@mkdir -p $(OUT)

test: | $(OUT)  ## Phase 1 reference implementation unit tests
	@echo "== Phase 1: reference implementation =="
	@$(GCC) $(CF) tests/test_snapping.c src/snapping.c -o $(OUT)/test_snapping$(EXE) $(LIBS)
	@$(OUT)/test_snapping$(EXE)

lib: | $(OUT)  ## build the mechanism as a shared library for the oracle
	@$(GCC) $(ORACLE_CF) -Wall -Wextra -Isrc -fPIC -shared src/snapping.c 	    -o $(OUT)/libsnap$(SO) $(LIBS)

libpair: | $(OUT)  ## the same source, contracting and not -- the Phase 3 axis
	@$(GCC) $(ORACLE_CF) -Wall -Isrc -fPIC -shared src/snapping.c 	    -o $(OUT)/libsnap_on$(SO) $(LIBS)
	@$(GCC) $(ORACLE_CF) -ffp-contract=off -Wall -Isrc -fPIC -shared src/snapping.c 	    -o $(OUT)/libsnap_off$(SO) $(LIBS)

# Phase 3: the same source under the transformations the criterion predicts are
# unsafe. Each is a -D away, so the arithmetic under test changes while the
# measurement code does not change at all.
variants: | $(OUT)  ## LN variants: correctly rounded, double rounded, plain libm
	@$(GCC) $(ORACLE_CF) -Wall -Isrc -DLN_MODE=0 -fPIC -shared src/snapping.c 	    -o $(OUT)/libsnap_cr$(SO) $(LIBS)
	@$(GCC) $(ORACLE_CF) -Wall -Isrc -DLN_MODE=1 -fPIC -shared src/snapping.c 	    -o $(OUT)/libsnap_dround$(SO) $(LIBS)
	@$(GCC) $(ORACLE_CF) -Wall -Isrc -DLN_MODE=2 -fPIC -shared src/snapping.c 	    -o $(OUT)/libsnap_libm$(SO) $(LIBS)

sumpair: | $(OUT)  ## snap_sum with and without reassociation (-ffast-math)
	@$(GCC) $(ORACLE_CF) -Wall -Isrc -fPIC -shared src/snapping.c 	    -o $(OUT)/sum_plain$(SO) $(LIBS)
	@$(GCC) $(ORACLE_CF) -ffast-math -Wall -Isrc -fPIC -shared src/snapping.c 	    -o $(OUT)/sum_fast$(SO) $(LIBS)

# x87 needs GCC (clang rejects -mfpmath=387) and -fexcess-precision=fast, or the
# 80-bit intermediates are stored back to 64 bits and there is nothing to test.
# Where GCC cannot link, compile with GCC and link with clang: X87_LD=clang.
X87_CC ?= gcc
X87_LD ?= $(GCC)
x87pair: | $(OUT)  ## SSE2 against x87 at 80-bit, for the excess-precision test
	@$(X87_CC) -O2 -mfpmath=sse -msse2 -Wall -Isrc -fPIC -c src/snapping.c -o $(OUT)/sse2.o
	@$(X87_CC) -O2 -mfpmath=387 -fexcess-precision=fast -Wall -Isrc -fPIC 	    -c src/snapping.c -o $(OUT)/x87.o
	@$(X87_CC) -O2 -fPIC -c tools/x87/pc.c -o $(OUT)/pc.o
	@$(X87_LD) -shared $(OUT)/sse2.o -o $(OUT)/libsnap_sse2$(SO) $(LIBS)
	@$(X87_LD) -shared $(OUT)/x87.o $(OUT)/pc.o -o $(OUT)/libsnap_x87$(SO) $(LIBS)

oracle: lib libpair  ## Phase 2 oracle tests
	@echo "== Phase 2: exact realized-epsilon oracle =="
	@$(PY) -m unittest discover -s tests -p 'test_measure.py' -q 2>&1 | tail -3
	@$(PY) -m unittest discover -s tests -p 'test_probe.py'   -q 2>&1 | tail -3
	@$(PY) -m unittest discover -s tests -p 'test_search.py'  -q 2>&1 | tail -3
	@$(PY) -m unittest discover -s tests -p 'test_oracle.py'  -q 2>&1 | tail -3

probe:  ## day-0 findings F1, F2, F3, F5
	@$(MAKE) -C experiments/00_probe all GCC=$(GCC)

check: | $(OUT)  ## dp-fp-check against this repo's own build and parameters
	@echo "== dp-fp-check =="
	@$(GCC) $(ORACLE_CF) -Isrc -S src/snapping.c -o $(OUT)/check.s
	@$(PY) tools/dp-fp-check --asm $(OUT)/check.s --source src/snapping.c 	    --flags "$(ORACLE_CF)" --epsilon 0.1 --sensitivity 1 --lower -100 --upper 100

matrix: | $(OUT)  ## emitted FP ops per (arch, -O level)
	@sh tools/matrix.sh "$(GCC)" "$(OUT)"

# Every headline number in docs/, from clean. This is the target a reviewer runs.
reproduce: clean
	@$(MAKE) test
	@$(MAKE) probe ARCH=-march=x86-64-v3
	@$(MAKE) matrix
	@$(MAKE) variants libpair sumpair
	-@$(MAKE) x87pair
	@$(PY) -m unittest discover -s tests -p 'test_*.py' -v
	@$(MAKE) check
	@echo
	@echo "== reproduce: all headline numbers regenerated from clean =="

clean:
	@rm -rf $(OUT)
	@$(MAKE) -C experiments/00_probe clean

.PHONY: all test probe lib libpair variants sumpair x87pair oracle check matrix reproduce clean
