.PHONY: setup run-brain run-limbs run-senses run-vault run-vault-web run-mysql run-nacos run-reality reset-appeal-demo lint test verify help

ROOT := $(shell pwd)

help:
	@echo "Anima targets: setup | run-mysql | run-nacos | run-reality | run-brain | run-limbs | run-senses | run-vault | run-vault-web | reset-appeal-demo | lint | test | verify"

setup:
	@bash harness/scripts/setup-env.sh

run-mysql:
	@bash harness/scripts/start-mysql.sh

reset-appeal-demo:
	@bash harness/scripts/reset-trip-appeal-demo.sh

run-nacos:
	@bash harness/scripts/start-nacos.sh

run-reality:
	@bash harness/scripts/start-reality.sh

run-brain:
	@bash harness/scripts/start-brain.sh

run-limbs:
	@bash harness/scripts/start-limbs.sh

run-senses:
	@bash harness/scripts/start-senses.sh

run-vault:
	@bash harness/scripts/start-vault.sh

run-vault-web:
	@bash harness/scripts/start-vault-web.sh

lint:
	@bash scripts/lint.sh

test:
	@bash scripts/test.sh

verify:
	@bash scripts/verify/smoke-test.sh
