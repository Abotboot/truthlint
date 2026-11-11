# tinyretry

A tiny, dependency-free retry decorator with exponential backoff.
**Sample repository for truthlint**: everything here is consistent, so truthlint should report no findings.

## Requirements

- Python 3.10+

## Installation

```bash
pip install -e ".[dev]"
```

## Usage

```python
from tinyretry import retry

@retry(attempts=3)
def flaky():
    ...
```

The CLI prints the effective policy:

```bash
tinyretry --attempts 5
```

## Development

```bash
make test
make lint
```

See [the design notes](docs/design.md) and the [usage section](#usage).

## Project layout

```
tinyretry/
├── src/
│   └── tinyretry/
│       ├── __init__.py
│       └── cli.py
├── tests/
│   └── test_retry.py
└── pyproject.toml
```
