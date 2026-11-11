# Drift API

A small FastAPI service for managing users. **Sample repository for truthlint** -
it contains deliberate inconsistencies between docs, config and code.

## Requirements

- Python 3.8+
- Docker (optional)

## Getting started

```bash
git clone https://github.com/example/drift-api.git
cd drift-api
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
python scripts/seed_db.py
uvicorn app.main:app --reload
```

Run the test-suite and linters:

```bash
make test
make lint
```

Or start everything with Docker:

```bash
docker compose up api worker
```

After installing, the `drift-api` command is available:

```bash
drift-api --help
```

See the [architecture notes](docs/ARCHITECTURE.md) and the [API reference](#api-reference).

## Project structure

```
drift-api/
├── app/
│   ├── main.py          # FastAPI app
│   ├── config.py        # settings from environment
│   ├── cache.py
│   └── routes/
│       └── users.py     # user endpoints
├── scripts/
│   └── seed.py
├── tests/
└── Dockerfile
```

## API

`GET /users` returns all users. Configuration lives in `app/settings.py`.
