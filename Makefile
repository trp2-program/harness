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

# starts the harness again whenever it stops; stops are in state/stops.jsonl
serve:
	uv run --env-file .env python -m harness.keeper

image:
	docker build --platform linux/amd64 -t harness:dev .

up: image
	docker rm -f harness 2>/dev/null || true
	docker run -d --name harness --env-file .env -e HARNESS_STATE_DIR=/data/state -e HARNESS_WORKDIR=/data/work \
		-v "$(CURDIR)/state/docker:/data" -p 8080:8080 harness:dev

rehearse:
	uv run --env-file .env python scripts/rehearse.py

tunnel:
	uv run python scripts/tunnel.py 8080

.PHONY: test lint fmt run serve image up tunnel rehearse
