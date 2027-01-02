CODE = src/ tests/ agents/ safeotc/ evals/ mcp_server/ deploy/ scripts/ brand-ai-growth-suite/ storefront/*.py app.py

.PHONY: install evals test test-integration test-security test-all lint format typecheck secret-scan run platform voice storefront clean

install:
	pip install -e ".[dev,platform]"
	pre-commit install

test:
	pytest tests/unit/ tests/security/ -v

test-integration:
	pytest tests/integration/ -v -m integration

test-security:
	pytest tests/security/ -v -m security

test-all:
	pytest tests/ -v

lint:
	ruff check $(CODE)
	ruff format --check $(CODE)

format:
	ruff check --fix $(CODE)
	ruff format $(CODE)

typecheck:
	mypy src/

evals:
	python -m evals run

secret-scan:
	detect-secrets scan --all-files --exclude-files '\.env\.example'

run:
	python app.py

# Set SAFEOTC_ENV and SAFEOTC_ADMIN_KEY first, and build frontend/. See README.md.
platform:
	python -m safeotc.api

voice:
	python -m src.voice.server

storefront:
	cd storefront/web && npm install && npm run build
	python -m storefront.app

clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
	rm -rf .mypy_cache .pytest_cache .ruff_cache
