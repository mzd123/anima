.PHONY: setup run-brain run-limbs run-senses run-nvwa run-nvwa-web run-mysql lint test verify help

ROOT := $(shell pwd)

help:
	@echo "Dawn targets: setup | run-mysql | run-brain | run-limbs | run-senses | run-nvwa | run-nvwa-web | lint | test | verify"

setup:
	@bash harness/scripts/setup-env.sh

run-mysql:
	@bash harness/scripts/start-mysql.sh

run-brain:
	@bash harness/scripts/start-brain.sh

run-limbs:
	@bash harness/scripts/start-limbs.sh

run-senses:
	@bash harness/scripts/start-senses.sh

run-nvwa:
	@bash harness/scripts/start-nvwa.sh

run-nvwa-web:
	@bash harness/scripts/start-nvwa-web.sh

lint:
	@bash scripts/lint.sh

test:
	@bash scripts/test.sh

verify:
	@bash scripts/verify/smoke-test.sh
