# Platurum (BR-610): the regtest BOLT12 stand — offers made by CLN and CLN's own decode of them, recorded as the expected
# values of the offer reader's cell. Run in the background; `record` queues itself (scripts/test-lock) and holds the
# heavy-work lock for its run (<= 25 min). README.md says the rest.
#
#   make -C contrib/platurum/regtest-bolt12 record    record the offers into <main checkout>/.apk-build/regtest-bolt12-runs/
#   make -C contrib/platurum/regtest-bolt12 clean     remove the containers and networks a killed run left

.SUFFIXES:
.PHONY: help record clean

help:
	@sed -n '1,7p' Makefile

record:
	bash entry.sh

clean:
	docker ps -aq --filter label=platurum.bolt12.run | xargs -r docker rm -f
	docker network ls -q --filter label=platurum.bolt12.run | xargs -r docker network rm
