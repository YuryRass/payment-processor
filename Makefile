
lint-format:
	uv run ruff format --check .

lint-mypy:
	uv run mypy

lint-ruff:
	uv run ruff check

lint-deptry:
	uv run deptry .

lint: lint-format lint-ruff lint-mypy lint-deptry

fix-format:
	uv run ruff format .

fix-ruff:
	uv run ruff check --fix

fix: fix-format fix-ruff

test:
	uv run pytest --cov -n 5 -v

ci: lint test

clean: ## Clean up cache and temporary files
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
	find . -type d -name "*.egg-info" -exec rm -rf {} +
	rm -rf .pytest_cache/
	rm -rf .ruff_cache/
	rm -rf htmlcov/
	rm -rf .coverage
	