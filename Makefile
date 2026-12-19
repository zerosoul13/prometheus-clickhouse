SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c

ROOT := $(CURDIR)
export PATH := $(ROOT)/.runtime/bin:$(ROOT)/.runtime/prometheus:$(PATH)
export PYTHONUNBUFFERED := 1

PYTHON ?= python3
STACK_MODE ?= auto
VERIFY_MODE ?= auto
OVERLAY ?= talos-local

.PHONY: help bootstrap up down purge status logs test validate verify bench bench-quick deploy talos-up talos-down k8s-down evidence

help:
	@printf 'prometheus-clickhouse targets\n\n'
	@printf '  make bootstrap    Download and verify pinned native binaries and Grafana plugin\n'
	@printf '  make up           Start the local stack (Docker Compose when available, otherwise native binaries)\n'
	@printf '  make status       Show service health for the local stack\n'
	@printf '  make logs         Show logs (use SERVICE=clickhouse to filter)\n'
	@printf '  make validate     Run unit tests, shell checks, promtool config checks, and Kustomize/kubeconform validation\n'
	@printf '  make verify       Run golden PromQL comparison and live write/read/Grafana checks\n'
	@printf '  make bench        Run all load-test scenarios and write bench/results/latest.{json,md}\n'
	@printf '  make bench-quick  Run the baseline scenario at half duration for a quick check\n'
	@printf '  make evidence     Capture live ClickHouse schema, TTL, and compression evidence\n'
	@printf '  make talos-up     Create the Talos-native local cluster (requires talosctl and Docker)\n'
	@printf '  make deploy       Deploy the selected overlay (default talos-local) and wait for rollouts\n'
	@printf '  make k8s-down     Remove the deployed overlay from the current cluster\n'
	@printf '  make down         Stop the local stack; removes Kubernetes resources only with k8s-down/talos-down\n'
	@printf '  make purge        Stop the local stack and delete local data under .work\n'
	@printf '  make talos-down   Destroy the Talos-native local cluster\n'
	@printf '\nVariables: STACK_MODE=auto|native|compose VERIFY_MODE=auto|local|k8s OVERLAY=talos-local|cluster BENCH_ARGS=...\n'

bootstrap:
	$(PYTHON) scripts/bootstrap_native.py

up:
	$(PYTHON) scripts/stack.py up --mode $(STACK_MODE)

down:
	STACK_MODE=$(STACK_MODE) bash scripts/down.sh

purge:
	$(PYTHON) scripts/stack.py purge --mode $(STACK_MODE)

status:
	$(PYTHON) scripts/stack.py status --mode $(STACK_MODE)

logs:
	$(PYTHON) scripts/stack.py logs --mode $(STACK_MODE) $(if $(SERVICE),--service $(SERVICE),)

test:
	$(PYTHON) -m unittest discover -s tests -v

validate:
	bash scripts/validate.sh

verify:
	VERIFY_MODE=$(VERIFY_MODE) bash scripts/verify.sh

bench:
	bash scripts/bench.sh $(BENCH_ARGS)

bench-quick:
	bash scripts/bench.sh --scenarios baseline --duration-scale 0.5 --out bench/results/quick.json

evidence:
	$(PYTHON) scripts/evidence_schema.py --out docs/evidence/clickhouse-schema.json

deploy:
	OVERLAY=$(OVERLAY) bash scripts/deploy.sh

talos-up:
	bash scripts/talos-up.sh

talos-down:
	bash scripts/talos-down.sh

k8s-down:
	OVERLAY=$(OVERLAY) bash scripts/k8s-down.sh
