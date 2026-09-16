# Day-0 premise verification. `make -C experiments/00_probe` reproduces docs/00-day0-findings.md
#
# GCC: any compiler that contracts. Default `gcc` works on Linux, MSYS2 and CI.
# macOS needs real GCC, not AppleClang:  make GCC=/opt/homebrew/opt/gcc/bin/gcc-16
GCC  ?= gcc
# ARCH: e.g. ARCH=-march=x86-64-v3 to enable FMA on x86-64 (baseline has none)
ARCH ?=
OUT  ?= .build
# Every FP op, so the default-vs-off contrast is visible.
FMA   := 'v?fn?m(add|sub)[a-z0-9.]*|fm(add|sub)|mulsd|addsd|vmulsd|vaddsd|fmul|fadd'
# Fused ops only. Decides whether the vacuity guards apply at all: on a target
# with no FMA unit (baseline x86-64) nothing contracts, and 0 divergence is the
# correct answer rather than a failure.
FUSED := 'v?fn?m(add|sub)[a-z0-9.]*|fm(add|sub)'
# Windows will not execute an extension-less file, so binaries need .exe there.
# $(OS) is not reliably inherited by MSYS2 make, so fall back to uname, whose
# Windows variants (MINGW64_NT-..., MSYS_NT-..., CYGWIN_NT-...) all carry _NT.
ifeq ($(OS),Windows_NT)
EXE := .exe
else ifneq ($(findstring _NT,$(shell uname -s)),)
EXE := .exe
else
EXE :=
endif
CF  := -O2 $(ARCH)
OFF := -ffp-contract=off

all: f1 f2 f3 f5

$(OUT):
	@mkdir -p $(OUT)

f1: | $(OUT)  ## contraction emitted at plain -O2?
	@echo "== F1: assembly =="
	@$(GCC) $(CF) -S snap.c -o $(OUT)/d.s && $(GCC) $(CF) $(OFF) -S snap.c -o $(OUT)/o.s
	@echo "default:"; grep -oiE $(FMA) $(OUT)/d.s | tr '\n' ' '; echo
	@echo "off    :"; grep -oiE $(FMA) $(OUT)/o.s | tr '\n' ' '; echo

f2: | $(OUT)  ## pre-snap divergence rate
	@echo "== F2: pre-snap divergence =="
	@$(GCC) $(CF) pre.c predrv.c -o $(OUT)/pd$(EXE) -lm && $(GCC) $(CF) $(OFF) pre.c predrv.c -o $(OUT)/po$(EXE) -lm
	@$(OUT)/pd$(EXE) > $(OUT)/pd.txt; $(OUT)/po$(EXE) > $(OUT)/po.txt
	@awk 'NR==FNR{a[FNR]=$$1;next}{n++; if($$1!=a[FNR])d++} \
	      END{printf "differing: %d / %d\n", d+0, n}' $(OUT)/pd.txt $(OUT)/po.txt

# drive.c columns: ds  out(%.17g)  out(%a)  pre-snap(%a)
f3: | $(OUT)  ## the proposal's own experiment -- expect 0 divergences
	@echo "== F3: snapped-output divergence (proposal method) =="
	@$(GCC) $(CF) snap.c drive.c -o $(OUT)/bd$(EXE) -lm && $(GCC) $(CF) $(OFF) snap.c drive.c -o $(OUT)/bo$(EXE) -lm
	@$(GCC) $(CF) -S snap.c -o $(OUT)/f3.s
	@$(OUT)/bd$(EXE) > $(OUT)/bd.txt; $(OUT)/bo$(EXE) > $(OUT)/bo.txt
	@awk 'NR==FNR{p[FNR]=$$4;o[FNR]=$$3;next} \
	      {n++; if($$4!=p[FNR])P++; if($$3!=o[FNR])D++} \
	      END{printf "%d %d %d\n", P+0, D+0, n}' $(OUT)/bd.txt $(OUT)/bo.txt > $(OUT)/f3.res
	@read P D N < $(OUT)/f3.res; \
	 echo "pre-snap differing : $$P / $$N   (GUARD: must be > 0, else F3 measures nothing)"; \
	 echo "outputs  differing : $$D / $$N   (0 expected -- this is the point)"; \
	 if grep -qiE $(FUSED) $(OUT)/f3.s; then \
	   [ "$$P" -gt 0 ] || { echo "FAIL: contraction is inert; F3 is vacuous"; exit 1; }; \
	 else \
	   echo "note: no fused op emitted on this target -- guard not applicable"; \
	 fi

# drive2.c columns: ds S k d  preA outA  preB outB  preC outC
# (F4 in docs/00-day0-findings.md is the CI-only compiler x arch matrix --
#  see the `contraction` job in .github/workflows/verify.yml. No local target.)
f5: | $(OUT)  ## contraction sensitivity depends on WHICH multiply is fused
	@echo "== F5: contraction-sensitivity map (3 source spellings) =="
	@$(GCC) $(CF) snap2.c drive2.c -o $(OUT)/v2d$(EXE) -lm && $(GCC) $(CF) $(OFF) snap2.c drive2.c -o $(OUT)/v2o$(EXE) -lm
	@$(GCC) $(CF) -S snap2.c -o $(OUT)/f5.s
	@$(OUT)/v2d$(EXE) > $(OUT)/v2d.txt 2>/dev/null; $(OUT)/v2o$(EXE) > $(OUT)/v2o.txt 2>/dev/null
	@awk 'NR==FNR{for(i=5;i<=10;i++)a[FNR,i]=$$i; next} \
	      {n++; for(i=5;i<=10;i++) if($$i!=a[FNR,i]) c[i]++} \
	      END{printf "%d %d %d %d %d %d %d\n", c[5]+0,c[6]+0,c[7]+0,c[8]+0,c[9]+0,c[10]+0,n}' \
	      $(OUT)/v2d.txt $(OUT)/v2o.txt > $(OUT)/f5.res
	@read PA OA PB OB PC OC N < $(OUT)/f5.res; \
	 echo "boundary-targeted probes: $$N"; \
	 printf "%-9s %-20s %s\n" variant "pre-snap differing" "outputs differing"; \
	 printf "%-9s %-20s %s\n" A "$$PA / $$N" "$$OA / $$N"; \
	 printf "%-9s %-20s %s\n" B "$$PB / $$N" "$$OB / $$N"; \
	 printf "%-9s %-20s %s\n" C "$$PC / $$N" "$$OC / $$N"; \
	 [ "$$PA" -eq 0 ] || { echo "FAIL: variant A must be inert (S=+-1 is exact); got $$PA"; exit 1; }; \
	 if grep -qiE $(FUSED) $(OUT)/f5.s; then \
	   { [ "$$PB" -gt 0 ] && [ "$$PC" -gt 0 ]; } || { echo "FAIL: B and C must contract; got B=$$PB C=$$PC"; exit 1; }; \
	   echo "OK: A inert by construction, B and C live -- sensitivity is a source-spelling property"; \
	 else \
	   echo "note: no fused op emitted on this target -- B/C guard not applicable"; \
	 fi

clean:
	@rm -rf $(OUT)

.PHONY: all f1 f2 f3 f5 clean
