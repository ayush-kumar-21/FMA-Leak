# Day-0 premise verification. `make -C experiments/00_probe` reproduces docs/00-day0-findings.md
GCC ?= /opt/homebrew/opt/gcc/bin/gcc-16
CF  := -O2
OFF := -ffp-contract=off

all: f1 f2 f3

f1:  ## contraction emitted at plain -O2?
	@echo "== F1: assembly =="
	@$(GCC) $(CF) -S snap.c -o /tmp/d.s && $(GCC) $(CF) $(OFF) -S snap.c -o /tmp/o.s
	@echo "default:"; grep -oE 'fmadd|fmul|fadd' /tmp/d.s | tr '\n' ' '; echo
	@echo "off    :"; grep -oE 'fmadd|fmul|fadd' /tmp/o.s | tr '\n' ' '; echo

f2:  ## pre-snap divergence rate
	@echo "== F2: pre-snap divergence =="
	@$(GCC) $(CF) pre.c predrv.c -o /tmp/pd -lm && $(GCC) $(CF) $(OFF) pre.c predrv.c -o /tmp/po -lm
	@/tmp/pd > /tmp/pd.txt; /tmp/po > /tmp/po.txt
	@N=$$(wc -l < /tmp/pd.txt); D=$$(diff /tmp/pd.txt /tmp/po.txt | grep -c '^<'); \
	 echo "differing: $$D / $$N"

f3:  ## the proposal's own experiment -- expect 0 divergences
	@echo "== F3: snapped-output divergence (proposal method) =="
	@$(GCC) $(CF) snap.c drive.c -o /tmp/bd -lm && $(GCC) $(CF) $(OFF) snap.c drive.c -o /tmp/bo -lm
	@/tmp/bd > /tmp/bd.txt; /tmp/bo > /tmp/bo.txt
	@N=$$(wc -l < /tmp/bd.txt); D=$$(diff /tmp/bd.txt /tmp/bo.txt | grep -c '^<'); \
	 echo "differing: $$D / $$N   (0 expected -- this is the point)"

.PHONY: all f1 f2 f3
