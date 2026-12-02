# Service Booking and Order Management System

[![Python](https://img.shields.io/badge/Python-3.12%2B-blue)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.124%2B-009688)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17-336791)](https://www.postgresql.org/)
[![CI](https://github.com/Freezingle/backend-fztpl/actions/workflows/ci.yml/badge.svg)](https://github.com/Freezingle/backend-fztpl/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A FastAPI backend for a service booking and order management system: customers browse a service catalog and book appointments, while administrators manage services and move bookings through their lifecycle. Built with async PostgreSQL, JWT authentication with customer and admin roles, Alembic migrations, Docker, and a layered test suite.

## Overview

The backend keeps the architecture clear without adding unnecessary machinery: routers handle HTTP concerns, services hold business logic, repositories own data access, and SQLAlchemy manages persistence.

## Features

- FastAPI with versioned REST endpoints under `/api/v1`
- Async SQLAlchemy 2.x with PostgreSQL and `asyncpg`
- Alembic migrations using application metadata
- Pydantic v2 schemas and `pydantic-settings` configuration
- JWT bearer authentication with expiring access tokens
- Customer and admin roles, enforced by dependency-level authorization
- Argon2 password hashing through `pwdlib`
- Service catalog CRUD, restricted to administrators
- Booking lifecycle: `PENDING` → `CONFIRMED` → `IN_PROGRESS` → `COMPLETED`, plus cancellation
- Double-booking prevention backed by PostgreSQL row locks
- Centralized error responses
- Configurable CORS and logging
- Dockerfile and Docker Compose with PostgreSQL health checks
- Unit, integration, security, concurrency, and end-to-end tests
- Ruff linting, import sorting, and formatting
- GitHub Actions CI

## Architecture

```mermaid
flowchart TD
    Client[Client] --> Router[FastAPI Router]
    Router --> Service[Service Layer]
    Service --> Repository[Repository Layer]
    Repository --> Session[SQLAlchemy AsyncSession]
    Session --> Database[(PostgreSQL)]
```

The API layer validates HTTP input and output. The service layer enforces booking rules and role-based policy. The repository layer encapsulates database queries and locking.

## Request Flow

```mermaid
sequenceDiagram
    participant C as Client
    participant R as Router
    participant S as Booking Service
    participant Repo as Booking Repository
    participant DB as PostgreSQL
    C->>R: POST /api/v1/bookings/
    R->>S: customer, service, scheduled time
    S->>Repo: find overlapping booking (FOR UPDATE)
    Repo->>DB: SELECT bookings
    DB-->>Repo: existing rows
    Repo-->>S: overlap result
    S-->>R: BookingRead (or 409 Conflict)
    R-->>C: 201 Created
```

## Project Structure

```text
app/
  api/
    dependencies.py
    v1/
      endpoints/
        auth.py
        bookings.py
        health.py
        services.py
        users.py
      router.py
  core/
    config.py
    exceptions.py
    logging.py
    security.py
  db/
    base.py
    session.py
  models/
    booking.py
    service.py
    user.py
  repositories/
    booking_repository.py
    service_repository.py
    user_repository.py
  schemas/
    auth.py
    booking.py
    common.py
    service.py
    user.py
  services/
    auth_service.py
    booking_service.py
    service_service.py
alembic/
  versions/
tests/
  unit/
  integration/
  security/
  concurrency/
  e2e/
.github/workflows/
scripts/
```

## Tech Stack

- Python 3.12+
- FastAPI
- PostgreSQL
- SQLAlchemy 2.x async ORM
- Alembic
- Pydantic v2
- PyJWT
- pwdlib with Argon2
- Pytest, HTTPX, pytest-asyncio
- Ruff
- Docker and Docker Compose

## Getting Started

Clone the repository and copy the sample environment:

```bash
git clone https://github.com/Freezingle/backend-fztpl.git
cd backend-fztpl
cp .env.example .env
```

The `.env.example` file contains local development placeholders only. Do not commit `.env`.

## Local Python Setup

Create a virtual environment and install dependencies:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

On Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Run the API locally:

```bash
uvicorn app.main:app --reload
```

Open:

- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc
- Health: http://localhost:8000/api/v1/health

Create the first administrator account with the interactive script:

```bash
python -m scripts.create_admin
```

## Environment Variables

| Variable | Purpose |
| --- | --- |
| `APP_NAME` | Service name returned by health checks |
| `APP_ENV` | `development`, `testing`, or `production` |
| `DEBUG` | Enables debug behavior for local development |
| `LOG_LEVEL` | Python logging level |
| `API_V1_PREFIX` | Versioned API prefix |
| `DATABASE_URL` | Async SQLAlchemy database URL |
| `DATABASE_ECHO` | SQLAlchemy query logging toggle |
| `JWT_SECRET_KEY` | Secret used to sign JWTs |
| `JWT_ALGORITHM` | JWT signing algorithm, default `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token lifetime |
| `BACKEND_CORS_ORIGINS` | Comma-separated list of allowed origins |

Production must set a strong `JWT_SECRET_KEY`, disable `DEBUG`, and use explicit CORS origins.

## Database Migrations

Apply migrations:

```bash
alembic upgrade head
```

Create a new autogenerated migration after model changes:

```bash
alembic revision --autogenerate -m "describe change"
```

Alembic reads `DATABASE_URL` from the same application settings used by the API.

## Docker Usage

Build and start the API with PostgreSQL:

```bash
docker compose up --build
```

Stop services:

```bash
docker compose down
```

The API is available at http://localhost:8000. PostgreSQL data is stored in the named `postgres_data` volume. Compose credentials are for local development only.

## API Endpoints

All endpoints are prefixed with `/api/v1`. Protected endpoints require `Authorization: Bearer <token>`.

| Method | Path | Access | Description |
| --- | --- | --- | --- |
| `GET` | `/health` | Public | Basic service health |
| `GET` | `/ready` | Public | Database readiness check |
| `POST` | `/auth/register` | Public | Register a customer account |
| `POST` | `/auth/login` | Public | Exchange credentials for a bearer token |
| `GET` | `/auth/me` | Authenticated | Return the authenticated user |
| `GET` | `/users/{user_id}` | Authenticated | Return the authenticated user's account details |
| `POST` | `/services/` | Admin | Create a service |
| `GET` | `/services/` | Public | List services with pagination and search |
| `GET` | `/services/{service_id}` | Public | Return a single service |
| `PATCH` | `/services/{service_id}` | Admin | Update a service |
| `DELETE` | `/services/{service_id}` | Admin | Delete a service |
| `POST` | `/bookings/` | Authenticated | Book a service |
| `GET` | `/bookings/me` | Authenticated | List the caller's bookings, filterable by status |
| `POST` | `/bookings/{booking_id}/cancel` | Authenticated (owner) | Cancel a booking |
| `GET` | `/bookings/` | Admin | List all bookings, filterable by status and service |
| `PATCH` | `/bookings/{booking_id}/status` | Admin | Advance or change a booking's status |

## Authentication Flow

```mermaid
flowchart TD
    Credentials[Credentials] --> AuthService[Authentication Service]
    AuthService --> PasswordVerification[Password Verification]
    PasswordVerification --> JWT[JWT Access Token]
    JWT --> Bearer[Bearer Authentication]
```

Passwords are hashed with Argon2. Successful login returns an expiring JWT access token. Authenticated requests must include:

```http
Authorization: Bearer <token>
```

Refresh tokens are intentionally not included, so the API does not demonstrate incomplete token rotation or storage.

## Testing

Install the development dependencies (this also installs the app in editable mode):

```bash
python -m pip install -e ".[dev]"
```

Run the whole suite:

```bash
pytest
```

### Test layers

| Directory | Purpose |
| --- | --- |
| `tests/unit` | Service and security logic against in-memory repository doubles. No database or HTTP layer. |
| `tests/integration` | Repositories, services and endpoints against an isolated SQLite database per test. |
| `tests/security` | Authentication, authorization/IDOR, token forgery, CORS and error-leak checks. |
| `tests/concurrency` | Double-booking and status races against PostgreSQL row locks. |
| `tests/e2e` | Complete customer and admin journeys through the public API. |

Every test receives its own SQLite file under `tmp_path`, so no external service is required and tests are isolated from each other.

### Concurrency tests

`tests/concurrency` requires PostgreSQL: SQLite ignores `SELECT ... FOR UPDATE`, so it cannot demonstrate that the booking lock prevents double-booking. Point `TEST_POSTGRES_URL` at a disposable database; the fixtures create and drop their own schema.

```bash
TEST_POSTGRES_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/testdb pytest tests/concurrency
```

Without that variable the concurrency tests are skipped, so a plain `pytest` run still passes. Production and Docker use PostgreSQL, and CI starts a PostgreSQL service so this layer runs there too.

## Linting / Formatting

Check formatting:

```bash
ruff format --check .
```

Lint:

```bash
ruff check .
```

Format files:

```bash
ruff format .
```

## CI/CD

GitHub Actions runs on pushes to `main` and pull requests. The workflow installs the package with development dependencies, checks Ruff formatting, runs Ruff linting, and executes pytest against a PostgreSQL service container (`postgres:17-alpine`). The service is exposed as `TEST_POSTGRES_URL`, so the concurrency tests run in CI instead of being skipped.

## Security Notes

- Secrets are read from environment variables.
- `.env` is ignored by Git and must never be committed.
- `.env.example` contains local placeholders only.
- Passwords are never stored or returned in plaintext.
- JWT access tokens expire.
- Admin-only endpoints are enforced server-side, not just in the UI.
- Customers can only cancel their own bookings.
- Error responses avoid stack traces, SQL details, file paths, and secrets.
- Production must use explicit CORS origins and a strong JWT secret.

## Contributing

Issues and pull requests are welcome. Keep changes focused, tested, and aligned with the layered architecture.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE).

## Author

Anmol Khatiwada
