# Platurum (BR-458): the emulator test harness. Run in the background; each target queues itself (scripts/test-lock)
# and holds the machine's heavy-work lock only for its emulator session (<= 45 min). README.md says the rest.
#
#   make -C contrib/platurum/emulator smoke REF=<commit> [ONLY=S1,S2]   build (or reuse) the emulator APK of REF, run S1–S4
#   make -C contrib/platurum/emulator prove REF=<commit> ONLY=<S1..S4>  each named fault of ONE scenario: red on its check, then green
#   make -C contrib/platurum/emulator verdict EVIDENCE=<dir>             print and validate a verdict
#   make -C contrib/platurum/emulator clean                              remove leftovers (refused while a session runs)

REF ?=
ONLY ?=
EVIDENCE ?=

.PHONY: help smoke prove verdict clean

help:
	@sed -n '1,10p' Makefile

smoke:
	bash entry.sh smoke "$(REF)" "$(ONLY)"

prove:
	bash entry.sh prove "$(REF)" "$(ONLY)"

verdict:
	python3 -I -B emu.py verdict --evidence "$(EVIDENCE)"

clean:
	bash clean.sh
