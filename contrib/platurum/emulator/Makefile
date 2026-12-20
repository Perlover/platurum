# Platurum (BR-458): the emulator test harness. Run in the background; each target queues itself (scripts/test-lock)
# and holds the machine's heavy-work lock only for its emulator session (<= 45 min); a smoke is several sessions, one after
# another (sessions.txt). README.md says the rest.
#
#   make -C contrib/platurum/emulator smoke REF=<commit> [ONLY=S1,S2] [API=35]   build (or reuse) the emulator APK of REF, run every scenario
#   make -C contrib/platurum/emulator prove REF=<commit> ONLY=<S1..S23> [API=35]  each named fault of ONE scenario: red on its check, then green
#   make -C contrib/platurum/emulator verdict EVIDENCE=<dir>             print and validate a verdict, or a smoke's run (its parts)
#   make -C contrib/platurum/emulator clean                              remove leftovers (refused while a session runs)
#   make -C contrib/platurum/emulator image [NOCACHE=all|sdk]            build the emulator image from Dockerfile.emu (BR-460)
#
# API: the Android version of the run — a level images.env pins a system image for (34, 35); empty: its EMU_API_DEFAULT.
# An unknown level is refused here, before entry.sh and any queue.
# PREVIOUS (BR-644): the previous release a scenario installs before REF (S26: the update over it) — a git ref; empty: the
# release REF updates, the highest tag v<a>.<b>.<c> below REF (BR-651; the release gate takes no other). Refused before any
# queue when the ref is unknown or, empty, when no such tag is below REF.

REF ?=
ONLY ?=
EVIDENCE ?=
API ?=
PREVIOUS ?=
NOCACHE ?=

.PHONY: help smoke prove verdict clean image

help:
	@sed -n '1,15p' Makefile

smoke prove:
	PLATURUM_EMU_API=$$(bash api.sh "$(API)") && export PLATURUM_EMU_API && \
	    PLATURUM_EMU_PREVIOUS="$(PREVIOUS)" bash entry.sh $@ "$(REF)" "$(ONLY)"

verdict:
	python3 -I -B emu.py verdict --evidence "$(EVIDENCE)"

clean:
	bash clean.sh

image:
	bash image.sh "$(NOCACHE)"
