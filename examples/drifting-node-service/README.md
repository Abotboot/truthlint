# Orders Service

Order-processing microservice written in TypeScript. **Sample repository for truthlint.**

## Prerequisites

- Node.js 14 or newer

## Setup

```bash
npm install
cp .env.example .env
npm run dev
```

## Scripts

| Command | Purpose |
|---|---|
| `npm run lint` | lint the code |

```bash
npm test
npm run lint
npm run start:prod
```

## Docker

```bash
docker build -t orders .
docker compose up orders
```

Read [CONTRIBUTING](CONTRIBUTING.md) before opening a pull request.
