test:
	uv run pytest -q

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff format .
	uv run ruff check --fix .

run:
	uv run python -m harness

image:
	docker build --platform linux/amd64 -t harness:dev .

.PHONY: test lint fmt run image
