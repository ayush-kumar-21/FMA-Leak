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

CF   := -O2 -Wall -Wextra -Isrc -Itests
LIBS := -lmpfr -lgmp -lm

all: test probe

$(OUT):
	@mkdir -p $(OUT)

test: | $(OUT)  ## Phase 1 reference implementation unit tests
	@echo "== Phase 1: reference implementation =="
	@$(GCC) $(CF) tests/test_snapping.c src/snapping.c -o $(OUT)/test_snapping$(EXE) $(LIBS)
	@$(OUT)/test_snapping$(EXE)

probe:  ## day-0 findings F1, F2, F3, F5
	@$(MAKE) -C experiments/00_probe all GCC=$(GCC)

clean:
	@rm -rf $(OUT)
	@$(MAKE) -C experiments/00_probe clean

.PHONY: all test probe clean
