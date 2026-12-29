# The wallet's Python tests on this machine: every target goes through the project's test queue ONCE (scripts/test-lock,
# the project's own copy of the queue wrapper: no skill, no agent needed) — run-tests.sh calls it; nothing here wraps a
# wrapped command again.
#
#   make -C contrib/platurum/tests test-full [REF=<commit>] [OUT=/abs/dir] [SHARDS=<fewer than the cap>]
#                                   the whole tests/ in containers (the cap: SHARD_CAP in run-tests.sh), under the queue
#                                   and then the machine's heavy-work lock (APK builds, the emulator)
#   make -C contrib/platurum/tests test-files FILES="tests/test_x.py tests/qml/test_y.py" [REF=…] [OUT=…] [SHARDS=1]
#                                   the given test files in up to four containers (SHARDS=1: all in one), under the queue only
#   make -C contrib/platurum/tests test-lock-cell
#                                   the proving cell of the queue (host: systemd, flock, docker; temporary lock files)
#   make -C contrib/platurum/tests regtest [CASES="TestLightningAB test_watchtower"] [OUT=/abs/dir] [NOT_FOR_FORK=run]
#                                   [CASE_TIMEOUT=<s>]   the REGTEST tier (BR-509, regtest/run-regtest.sh): Electrum's own
#                                   regtest suite (tests/regtest.py) in ONE container of the pinned stand image, under the
#                                   queue and the heavy-work lock; NOT part of test-full: run it before a release, and
#                                   after changes to channels, watchers or swaps (details: regtest/README.md)
#
# Start a run that may wait in the queue in the background; never wrap a target in flock (a caller holding the
# heavy-work lock is refused at once — heavy-lock.sh check).

.SUFFIXES:
.DEFAULT_GOAL := help
.PHONY: help test-full test-files test-lock-cell regtest

ifeq ($(wildcard run-tests.sh),)
$(error run this Makefile from its own directory: make -C contrib/platurum/tests <target>)
endif

# the project's queue wrapper; `override`: a command-line value cannot replace it and run a target outside the queue.
# No tier passes `--memory-max=` to it: the run's scope holds only bash and the `docker run` clients — the tests run in
# containers, the Docker daemon's children, outside the scope (TEST-LOCK.md law 6), so a scope ceiling would bound
# nothing that weighs. The containers' weight is measured beside SHARD_CAP in run-tests.sh; PLATURUM_TEST_MEMORY can
# add a limit per container.
override TEST_RUN := ../../../scripts/test-lock

# Only a value given on the make command line counts: a REF, OUT, SHARDS or FILES left in a shell's environment would
# otherwise make a run test another commit, or other files, without a word.
ifneq ($(origin REF),command line)
override REF :=
endif
ifneq ($(origin OUT),command line)
override OUT :=
endif
ifneq ($(origin SHARDS),command line)
override SHARDS :=
endif
ifneq ($(origin FILES),command line)
override FILES :=
endif
ifneq ($(origin CASES),command line)
override CASES :=
endif
ifneq ($(origin NOT_FOR_FORK),command line)
override NOT_FOR_FORK :=
endif
ifneq ($(origin CASE_TIMEOUT),command line)
override CASE_TIMEOUT :=
endif

help:
	@sed -n '4,16p' Makefile

test-full:
	bash run-tests.sh full $(if $(REF),--ref '$(REF)') $(if $(OUT),--out '$(OUT)') $(if $(SHARDS),--shards '$(SHARDS)')

test-files:
	@[ -n '$(FILES)' ] || { echo 'test-files: give FILES="tests/test_x.py ..."' >&2; exit 2; }
	bash run-tests.sh files $(if $(REF),--ref '$(REF)') $(if $(OUT),--out '$(OUT)') $(if $(SHARDS),--shards '$(SHARDS)') -- $(FILES)

test-lock-cell:
	bash heavy-lock.sh check
	$(TEST_RUN) bash test-lock-cell.sh

regtest:
	bash regtest/run-regtest.sh $(if $(CASES),--cases '$(CASES)') $(if $(OUT),--out '$(OUT)') $(if $(NOT_FOR_FORK),--not-for-fork '$(NOT_FOR_FORK)') $(if $(CASE_TIMEOUT),--case-timeout '$(CASE_TIMEOUT)')
