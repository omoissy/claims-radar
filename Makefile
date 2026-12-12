.PHONY: setup demo refresh labels test llm-demo clean

PY ?= python3

setup:
	$(PY) -m pip install -e ".[dev]"

demo:            ## offline replay from committed data (no network)
	claims-radar demo

refresh:         ## pull live data (needs network and poppler-utils for pdftotext)
	claims-radar refresh
	claims-radar labels

labels:
	claims-radar labels

test:
	$(PY) -m pytest -q

llm-demo:        ## optional: brief wording by a small local open model on CPU
	$(PY) -m pip install -e ".[llm]"
	claims-radar demo --model Qwen/Qwen2.5-0.5B-Instruct

clean:
	rm -rf data/warehouse .pytest_cache
