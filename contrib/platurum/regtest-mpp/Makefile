# Platurum (BR-290): the regtest MPP stand — a receiver (this tree's Electrum) with three channels of inbound
# ≈ 600 000 / 508 000 / 236 000 sat from three different LND peers, paid by LND, CLN and Electrum senders.
# Run in the background; `measure` queues itself (scripts/test-lock) and holds the heavy-work lock for its run
# (<= 80 min). README.md says the rest.
#
#   make -C contrib/platurum/regtest-mpp measure [REF=<commit>] [SENDERS=lnd,cln,electrum] [CASES=…]
#        REF empty: a copy of this checkout's working tree (uncommitted changes included)
#        CASES: amounts in sat, M (the stand's M of the inbound read just before), any:<sat> (no amount, paid with <sat>)
#   make -C contrib/platurum/regtest-mpp clean     remove the containers and networks a killed run left

REF ?=
SENDERS ?= lnd,cln,electrum
CASES ?= 600000,900000,1200000,M,1340000,any:900000,any:1200000

.PHONY: help measure clean

help:
	@sed -n '1,11p' Makefile

measure:
	bash entry.sh "$(REF)" "$(SENDERS)" "$(CASES)"

clean:
	docker ps -aq --filter label=platurum.mpp.run | xargs -r docker rm -f
	docker network ls -q --filter label=platurum.mpp.run | xargs -r docker network rm
