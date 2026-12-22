PYTHON ?= python3
ALGORITHM ?= push-pull
NODES ?= 500
LOSS ?= 0.30
FAILURE ?= 0.30
SEED ?= 42
OUT ?= reproduced
TRIALS ?= 120
QUICK_TRIALS ?= 5

.PHONY: help run demo test quick experiment plots deps

help:
	@printf '%s\n' 'make run         Один прогон с настраиваемыми параметрами' 'make demo        Сравнение шести алгоритмов при одинаковых сбоях' 'make test        Проверки симулятора' 'make quick       Сокращённая серия опытов' 'make experiment  Полная серия опытов' 'make plots       Графики из каталога OUT' 'make deps        Установка Matplotlib' '' 'Пример: make run ALGORITHM=broadcast NODES=128 LOSS=0 FAILURE=0' 'Готовые графики: make plots OUT=results'

run:
	$(PYTHON) -B simulator.py "$(ALGORITHM)" --nodes "$(NODES)" --loss "$(LOSS)" --failure "$(FAILURE)" --seed "$(SEED)"

demo:
	@printf '%s\n' 'Алгоритм       | Охват   | T95, мс | T100, мс | Копий'
	@set -e; for algorithm in unicast multicast broadcast push push-pull adaptive-push; do \
	  output=$$($(PYTHON) -B simulator.py "$$algorithm" --nodes "$(NODES)" --loss "$(LOSS)" --failure "$(FAILURE)" --seed "$(SEED)"); \
	  printf '%s\n' "$$output" | $(PYTHON) -c 'import json, sys; row = json.load(sys.stdin); times = [row[key] if row[key] is not None else "—" for key in ("t95_ms", "t100_ms")]; print("{:<14} | {:>3}/{:<3} | {:>7} | {:>8} | {:>5}".format(row["algorithm"], row["informed"], row["live_nodes"], *times, row["copies"]))'; \
	done

test:
	$(PYTHON) -B -m unittest -v

quick:
	$(PYTHON) -B experiment.py --trials "$(QUICK_TRIALS)" --out "$(OUT)"

experiment:
	$(PYTHON) -B experiment.py --trials "$(TRIALS)" --out "$(OUT)"

plots:
	$(PYTHON) -B plots.py --data "$(OUT)"

deps:
	$(PYTHON) -m pip install -r requirements-plots.txt
