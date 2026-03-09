# ChipAgentix — Developer Makefile

.PHONY: install lint typecheck test test-unit test-integration clean run-example

install:
	pip install -e ".[dev]"
	pre-commit install

lint:
	ruff check chip_architect/
	ruff check tests/

typecheck:
	mypy chip_architect/core/ chip_architect/supervisor/ chip_architect/hitl/ --ignore-missing-imports

test-unit:
	pytest tests/test_core_state.py -v

test-integration:
	pytest tests/integration/ -v -x

test:
	pytest -v --tb=short

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -name "*.pyc" -delete
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage

run-example:
	chip-agentix run --spec examples/alu_8bit.yaml --pdk sky130 --name alu_8bit

chroma-start:
	docker run -d -p 8000:8000 --name chroma chromadb/chroma

chroma-stop:
	docker stop chroma && docker rm chroma

show-tree:
	find chip_architect -name "*.py" | sort
