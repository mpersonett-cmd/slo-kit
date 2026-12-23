# Developer shortcuts. Everything runs inside .venv.
VENV ?= .venv
BIN  := $(VENV)/bin
PROMTOOL ?= promtool

.PHONY: help venv test lint format generate check promtool demo demo-down

help:  ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

venv:  ## create .venv and install slo-kit with dev tools
	python3 -m venv $(VENV)
	$(BIN)/pip install -e '.[dev]'

test:  ## run the test suite with coverage
	$(BIN)/pytest --cov

lint:  ## ruff lint and format check
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

format:  ## apply ruff fixes and formatting
	$(BIN)/ruff check --fix .
	$(BIN)/ruff format .

generate:  ## regenerate committed example and demo output
	$(BIN)/slo-kit generate examples/*.yaml --out examples/generated
	$(BIN)/slo-kit generate demo/slo/*.yaml --out demo/generated

check: lint test  ## everything CI runs except promtool
	$(BIN)/slo-kit validate --strict examples/*.yaml demo/slo/*.yaml
	$(BIN)/slo-kit generate examples/*.yaml --out examples/generated --check
	$(BIN)/slo-kit generate demo/slo/*.yaml --out demo/generated --check

promtool:  ## check and unit-test generated rules (needs promtool on PATH)
	$(PROMTOOL) check rules examples/generated/rules/*.yaml demo/generated/rules/*.yaml tests/golden/rules/*.yaml
	$(PROMTOOL) test rules tests/promtool/*.test.yaml

demo:  ## start the demo stack (Docker)
	cd demo && docker compose up -d
	@echo "Grafana: http://localhost:3000  Prometheus: http://localhost:9090  App: http://localhost:8080/admin"

demo-down:  ## stop the demo stack
	cd demo && docker compose down -v
