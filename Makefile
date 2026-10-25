# Top-level targets. `make test` runs the Phase 1 reference implementation's
# unit tests; `make probe` reruns the day-0 findings in experiments/00_probe.
#
# Requires MPFR (assumption #2's correctly-rounded LN):
#   Debian/Ubuntu  apt-get install libmpfr-dev
#   macOS          brew install mpfr
#   MSYS2          pacman -S mingw-w64-x86_64-mpfr
GCC ?= gcc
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

# MSYS2 and the python.org installer provide `python`; `python3` is usually absent on Windows.
ifneq ($(EXE),)
PY ?= python
else
PY ?= python3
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

# Homebrew (Apple Silicon /opt/homebrew, Intel /usr/local) is not on the default
# compiler search path, so MPFR is "not found" even when installed.
BREW := $(shell brew --prefix 2>/dev/null)
ifneq ($(BREW),)
BREW_CF   := -I$(BREW)/include
BREW_LIBS := -L$(BREW)/lib
endif

CF   := -O2 -Wall -Wextra -Isrc -Itests $(BREW_CF)
LIBS := $(BREW_LIBS) -lmpfr -lgmp -lm

# ORACLE_CF: the configuration under test. The whole point of the oracle is that
# this varies -- contraction on/off, -march, -O level, x87, fast-math -- while
# the measurement code does not change at all.
# arm64 has FMA in the base ISA and rejects -march=x86-64-v3.
ifneq ($(filter arm64 aarch64,$(shell uname -m)),)
ORACLE_CF ?= -O2
else
ORACLE_CF ?= -O2 -march=x86-64-v3
endif

all: test probe oracle

$(OUT):
	@mkdir -p $(OUT)

test: | $(OUT)  ## Phase 1 reference implementation unit tests
	@echo "== Phase 1: reference implementation =="
	@$(GCC) $(CF) tests/test_snapping.c src/snapping.c -o $(OUT)/test_snapping$(EXE) $(LIBS)
	@$(OUT)/test_snapping$(EXE)

lib: | $(OUT)  ## build the mechanism as a shared library for the oracle
	@$(GCC) $(ORACLE_CF) -Wall -Wextra -Isrc $(BREW_CF) -fPIC -shared src/snapping.c 	    -o $(OUT)/libsnap$(SO) $(LIBS)

libpair: | $(OUT)  ## the same source, contracting and not -- the Phase 3 axis
	@$(GCC) $(ORACLE_CF) -Wall -Isrc $(BREW_CF) -fPIC -shared src/snapping.c 	    -o $(OUT)/libsnap_on$(SO) $(LIBS)
	@$(GCC) $(ORACLE_CF) -ffp-contract=off -Wall -Isrc $(BREW_CF) -fPIC -shared src/snapping.c 	    -o $(OUT)/libsnap_off$(SO) $(LIBS)

# Phase 3: the same source under the transformations the criterion predicts are
# unsafe. Each is a -D away, so the arithmetic under test changes while the
# measurement code does not change at all.
variants: | $(OUT)  ## LN variants: correctly rounded, double rounded, plain libm
	@$(GCC) $(ORACLE_CF) -Wall -Isrc $(BREW_CF) -DLN_MODE=0 -fPIC -shared src/snapping.c 	    -o $(OUT)/libsnap_cr$(SO) $(LIBS)
	@$(GCC) $(ORACLE_CF) -Wall -Isrc $(BREW_CF) -DLN_MODE=1 -fPIC -shared src/snapping.c 	    -o $(OUT)/libsnap_dround$(SO) $(LIBS)
	@$(GCC) $(ORACLE_CF) -Wall -Isrc $(BREW_CF) -DLN_MODE=2 -fPIC -shared src/snapping.c 	    -o $(OUT)/libsnap_libm$(SO) $(LIBS)

sumpair: | $(OUT)  ## snap_sum with and without reassociation (-ffast-math)
	@$(GCC) $(ORACLE_CF) -Wall -Isrc $(BREW_CF) -fPIC -shared src/snapping.c 	    -o $(OUT)/sum_plain$(SO) $(LIBS)
	@$(GCC) $(ORACLE_CF) -ffast-math -Wall -Isrc $(BREW_CF) -fPIC -shared src/snapping.c 	    -o $(OUT)/sum_fast$(SO) $(LIBS)

# x87 needs GCC (clang rejects -mfpmath=387) and -fexcess-precision=fast, or the
# 80-bit intermediates are stored back to 64 bits and there is nothing to test.
# Where GCC cannot link, compile with GCC and link with clang: X87_LD=clang.
X87_CC ?= gcc
X87_LD ?= $(GCC)
x87pair: | $(OUT)  ## SSE2 against x87 at 80-bit, for the excess-precision test
	@$(X87_CC) -O2 -mfpmath=sse -msse2 -Wall -Isrc $(BREW_CF) -fPIC -c src/snapping.c -o $(OUT)/sse2.o
	@$(X87_CC) -O2 -mfpmath=387 -fexcess-precision=fast -Wall -Isrc $(BREW_CF) -fPIC 	    -c src/snapping.c -o $(OUT)/x87.o
	@$(X87_CC) -O2 -fPIC -c tools/x87/pc.c -o $(OUT)/pc.o
	@$(X87_LD) -shared $(OUT)/sse2.o -o $(OUT)/libsnap_sse2$(SO) $(LIBS)
	@$(X87_LD) -shared $(OUT)/x87.o $(OUT)/pc.o -o $(OUT)/libsnap_x87$(SO) $(LIBS)

# ZivSnap: the same source under contraction, no contraction, fast-math, and two
# builds with worst-case error INJECTED at the envelope's edge (see src/snapping.c).
ZS = $(GCC) $(ORACLE_CF) -Wall -Isrc $(BREW_CF) -fPIC -shared src/snapping.c
certified: lib | $(OUT)  ## ZivSnap: compiler-invariance of the certified mechanism
	@$(ZS) -o $(OUT)/libzs_0$(SO) $(LIBS)
	@$(ZS) -ffp-contract=off -o $(OUT)/libzs_off$(SO) $(LIBS)
	@$(ZS) -ffast-math -o $(OUT)/libzs_fm$(SO) $(LIBS)
	@$(ZS) -DSNAP_INJECT_LOG_ULPS=8 -DSNAP_INJECT_Y_ULPS=1 -o $(OUT)/libzs_p$(SO) $(LIBS)
	@$(ZS) -DSNAP_INJECT_LOG_ULPS=-8 -DSNAP_INJECT_Y_ULPS=-1 -o $(OUT)/libzs_m$(SO) $(LIBS)
	@echo "== ZivSnap: certified snapping =="
	@$(PY) -m unittest discover -s tests -p 'test_certified.py' -v 2>&1 | grep -E "^  |ok$$|FAIL|ERROR|^Ran|^OK"
	@$(PY) -m unittest discover -s tests -p 'test_ideal_epsilon.py' -v 2>&1 | grep -E "^  |ok$$|FAIL|ERROR|^Ran|^OK"

rag-eval:  ## plain vs grounded model on tests/rag_questions.json (needs a running Ollama + a model; RAG_ARGS=--set=...)
	@$(PY) tests/eval_rag.py $(RAG_ARGS)

ui-smoke:  ## click through the real page in headless Chrome (needs the server: `make graph`, Chrome, Node >= 22)
	@node tools/ui-smoke.mjs $(SMOKE_ARGS)

# The thesis gate: is the fused result ever worse than the unfused one? Exact rationals throughout, so any Python 3.
signed:  ## signed-error check: fused vs unfused against exact rational arithmetic
	@$(PY) experiments/00_probe/signed_error.py

bench: | $(OUT)  ## cost per draw: reference vs uncertified vs ZivSnap (C, ns)
	@$(GCC) -O2 -Wall -Isrc $(BREW_CF) tools/bench_zs.c src/snapping.c -o $(OUT)/bench_zs$(EXE) $(LIBS)
	@$(OUT)/bench_zs$(EXE) $(BENCH_ARGS)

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
	@$(GCC) $(ORACLE_CF) -Isrc $(BREW_CF) -S src/snapping.c -o $(OUT)/check.s
	@$(PY) tools/dp-fp-check --asm $(OUT)/check.s --source src/snapping.c 	    --flags="$(ORACLE_CF)" --epsilon 0.1 --sensitivity 1 --lower -100 --upper 100

matrix: | $(OUT)  ## emitted FP ops per (arch, -O level)
	@sh tools/matrix.sh "$(GCC)" "$(OUT)" "$(BREW_CF)"

# Every headline number in docs/, from clean. This is the target a reviewer runs.
reproduce: clean
	@$(MAKE) test
	@$(MAKE) probe $(if $(filter arm64 aarch64,$(shell uname -m)),,ARCH=-march=x86-64-v3)
	@$(MAKE) matrix
	@$(MAKE) lib variants libpair sumpair certified
	-@$(MAKE) x87pair
	-@$(MAKE) dpbound
	@$(MAKE) laplace-libs
	@$(PY) -m unittest discover -s tests -p 'test_*.py' -v
	@$(MAKE) check
	-@$(MAKE) llvm-matrix llvm-overhead
	@$(PY) tools/oracle/laplace_report.py | head -3
	@$(PY) tools/oracle/support_report.py | head -3
	@echo
	@echo "== reproduce: all headline numbers regenerated from clean =="

graph:  ## live project graph + runner at http://localhost:8777 (execution monitor at /monitor)
	@$(PY) tools/graph.py

# The execution monitor: every recipe line of a target with its process, make level, compiler stages, flags and
# the concept behind each, macros and #if branches, test results, and what the built libraries compute.
# Recorded in .monitor/runs/; `python tools/monitor.py show` replays the latest. MONITOR_ARGS=--output prints output.
monitor:  ## run a target under the execution monitor: make monitor T=reproduce [GCC=clang]
	@$(PY) tools/monitor.py run $(or $(T),test) $(if $(filter command line,$(origin GCC)),GCC=$(GCC)) $(MONITOR_ARGS)

compilers:  ## list every C compiler on this machine and what each can do
	@$(PY) tools/compilers.py

app:  ## the same graph in a native desktop window (needs uv)
	@uv run --with pywebview tools/app.py

clean:
	@rm -rf $(OUT)
	@$(MAKE) -C experiments/00_probe clean

.PHONY: graph monitor app compilers certified bench all test probe lib libpair variants sumpair x87pair oracle check matrix reproduce clean support laplace dpbound llvmcheck llvm-matrix llvm-overhead laplace-libs

# ---- the dp-bound LLVM pass (Phase 6a) ------------------------------------------------------------
# Needs clang and its matching LLVM development files:
#   MSYS2  pacman -S mingw-w64-x86_64-llvm mingw-w64-x86_64-clang      Debian  apt install llvm-dev clang
#   macOS  brew install llvm
CLANG       ?= clang
LLVM_CONFIG ?= llvm-config
LLVM_CXX    ?= clang++
PLUGIN      := $(OUT)/dpbound$(SO)
ifeq ($(EXE),.exe)
PLUGIN_LD := $(shell $(LLVM_CONFIG) --ldflags 2>/dev/null) $(shell $(LLVM_CONFIG) --link-shared --libs 2>/dev/null)
else ifeq ($(UNAME_S),Darwin)
PLUGIN_LD := -undefined dynamic_lookup
else
PLUGIN_LD :=
endif

dpbound: | $(OUT)  ## build the dp-bound LLVM pass plugin (skips with a message when LLVM development files are absent)
	@if command -v $(LLVM_CONFIG) >/dev/null 2>&1 && [ -f "$$($(LLVM_CONFIG) --includedir)/llvm/ADT/DenseMap.h" ]; then 	  $(LLVM_CXX) -std=c++17 -shared -fPIC -O1 $$($(LLVM_CONFIG) --cxxflags | sed 's/-std=c++[0-9]*//') tools/llvm/DpBound.cpp -o $(PLUGIN) $(PLUGIN_LD); 	else echo "skipped: no LLVM development files ($(LLVM_CONFIG) or its headers not found; see the comment above)"; fi

llvmcheck: dpbound  ## the dp-bound pass: verdict tests, one per row of its table
	@echo "== dp-bound LLVM pass =="
	@CLANG=$(CLANG) $(PY) -m unittest discover -s tests -p 'test_llvm_pass.py' -v 2>&1 | grep -E "^  |ok$$|FAIL|ERROR|^Ran|^OK|skipped"

llvm-matrix: dpbound  ## the pass's verdicts over clang x -O level x -ffp-contract, against the oracle
	@CLANG=$(CLANG) $(PY) tools/llvm/matrix.py

llvm-overhead: dpbound  ## compile-time cost of the pass on src/snapping.c
	@CLANG=$(CLANG) $(PY) tools/llvm/overhead.py

# ---- the oracle's second mechanism: diffprivlib's Laplace (Phase 6b) -----------------------------------
LAPCC = $(GCC) $(ORACLE_CF) -Wall -Isrc $(BREW_CF) -fPIC -shared src/laplace.c
laplace-libs: | $(OUT)
	@$(LAPCC) -ffp-contract=off -o $(OUT)/liblap_libm_off$(SO) $(LIBS)
	@$(LAPCC) -ffp-contract=fast -o $(OUT)/liblap_libm_on$(SO) $(LIBS)
	@$(LAPCC) -DLAP_MODE=1 -ffp-contract=off -o $(OUT)/liblap_cr_off$(SO) $(LIBS)
	@$(LAPCC) -DLAP_MODE=1 -ffp-contract=fast -o $(OUT)/liblap_cr_on$(SO) $(LIBS)

laplace: laplace-libs  ## diffprivlib's Laplace: support mismatch under libm / correctly rounded log, contraction on / off
	@echo "== second mechanism: diffprivlib Laplace =="
	@$(PY) -m unittest discover -s tests -p 'test_laplace.py' -v 2>&1 | grep -E "^  |ok$$|FAIL|ERROR|^Ran|^OK"
	@$(PY) tools/oracle/laplace_report.py

# ---- the exact support condition (Phase 6c) ------------------------------------------------------------
support: lib variants  ## the corrected ceiling on B (infinite-epsilon theorem), checked against the oracle
	@echo "== support theorem =="
	@$(PY) -m unittest discover -s tests -p 'test_support.py' -q 2>&1 | tail -3
	@$(PY) tools/oracle/support_report.py
