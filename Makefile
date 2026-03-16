.PHONY: up up-if-down check picker bench-suggest

up:
	./scripts/up

up-if-down:
	./scripts/up-if-down

check:
	uv sync --all-packages --group dev
	uv run ruff check .
	uv run mypy apps packages tests
	uv run pytest

picker:
	./scripts/launch-snippet-picker

bench-suggest:
	./scripts/bench-suggest
