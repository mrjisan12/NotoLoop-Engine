# NotoLoop Engine

Backend service and custom server-rendered admin panel built with **FastAPI**, **async PostgreSQL (SQLAlchemy 2.0 + asyncpg)**, **Alembic**, and **Jinja2**.

## Features

- **Student Authentication API (`/api/v1`)**: Registration (`signup`), JWT login (`login`), current-user profile (`me`), and health checks (`/health`, `/health/db`) with standardized JSON envelopes (`success`, `message`, `status_code`, `data`).
- **Custom Jinja2 Admin Panel (`/admin`)**:
  - **Dashboard & Analytics**: Live PostgreSQL user/role/status totals and 7-day signup statistics gated by `analytics:read` and `users:read`.
  - **Users & Academic Profiles**: Searchable, paginated user management with bcrypt password hashing and academic profile editing (`study_level_id`, `university_id`, `subject_id`, profile photo).
  - **Role-Based Access Control (RBAC)**: Built-in `super_admin`, `moderator`, and `student` roles plus custom staff roles with granular `resource:action` permissions and policy safeguards.
  - **Automatic Permission Discovery**: Scans registered FastAPI routes for `require_permission(...)` guards via the UI (**Permissions > Refresh permissions**) or CLI (`scripts.refresh_permissions`).
  - **Academic Setup Catalogues**: CRUD management for **Study Levels**, **Universities** (with optional acronym and logo upload), and **Subjects**, backed by paginated searchable dropdowns in profile forms.
  - **Notes Scaffold**: Route and template placeholder (`/admin/notes`) gated by `notes:read`.
- **Media Storage**: Validated JPG, PNG, and WebP image uploads (up to 5 MB and 20 million pixels) stored under `storage/profile_photo/` and `storage/logo/` through a pluggable `FileStorage` interface.
- **Security**: Signed `HttpOnly`, `SameSite=Strict` session cookies scoped to `/admin`, CSRF token validation on all admin `POST` forms, `Origin`/`Referer` checks, per-IP/channel auth rate limiting, and token/session invalidation on password changes.

## Tech Stack

- **Framework**: FastAPI, Uvicorn, Pydantic v2 (`pydantic-settings`)
- **Database**: PostgreSQL, SQLAlchemy 2.0 (async), `asyncpg`, Alembic
- **Templates & UI**: Jinja2, custom CSS (`app/static/css/admin.css`), vanilla JS (`app/static/js/admin.js`)
- **Auth & Media**: `PyJWT`, `bcrypt`, `itsdangerous`, `Pillow`
- **Testing & Tooling**: `pytest`, `pytest-asyncio`, `httpx`, `aiosqlite`, `ruff`, `djlint`, `playwright`

## Quick Start

### 1. Create and activate a virtual environment

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

On macOS/Linux:

```bash
python -m venv venv
source venv/bin/activate
```

### 2. Install dependencies

```powershell
# Include test, lint, and browser verification tools
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# Or runtime dependencies only
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 3. Configure environment variables

Copy `.env.example` to `.env` and update the PostgreSQL connection string, secrets, and initial admin credentials:

```powershell
Copy-Item .env.example .env
```

Generate two distinct random secrets for `SECRET_KEY` and `ADMIN_SESSION_SECRET`:

```powershell
.\venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

> Make sure the target PostgreSQL database (for example `notoloop`) exists before running migrations. Encode special characters in passwords (e.g. `@` as `%40`).

### 4. Run database migrations and seed initial data

```powershell
.\venv\Scripts\python.exe -m alembic upgrade head
.\venv\Scripts\python.exe -m scripts.seed_initial_data
```

### 5. Start the development server

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

### Local URLs

- **Admin Panel**: http://127.0.0.1:8000/admin
- **Swagger / OpenAPI Docs**: http://127.0.0.1:8000/docs
- **API Liveness**: http://127.0.0.1:8000/api/v1/health
- **Database Health Check**: http://127.0.0.1:8000/api/v1/health/db

Sign in to `/admin` using the `SUPER_ADMIN_USERNAME` and `SUPER_ADMIN_PASSWORD` configured in `.env`. Re-running `scripts.seed_initial_data` is idempotent and preserves existing accounts, passwords, and customized role permissions.

## Environment Variables

| Variable | Description | Default / Example |
| --- | --- | --- |
| `PROJECT_NAME` | Application title shown in OpenAPI docs | `"NotoLoop Engine"` |
| `VERSION` | Application version string | `1.0.0` |
| `API_V1_STR` | Prefix for v1 API routes | `/api/v1` |
| `ENVIRONMENT` | `development` or `production` (`production` requires `SESSION_COOKIE_SECURE=true`) | `development` |
| `DATABASE_URL` | Async PostgreSQL connection URL | `postgresql+asyncpg://postgres:...@localhost:5432/notoloop` |
| `SECRET_KEY` | JWT signing secret (min 32 chars, distinct from `ADMIN_SESSION_SECRET`) | — |
| `ADMIN_SESSION_SECRET` | Admin cookie signing secret (min 32 chars, distinct from `SECRET_KEY`) | — |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Student JWT lifetime in minutes (`1`–`1440`) | `30` |
| `ADMIN_SESSION_MAX_AGE` | Admin session cookie lifetime in seconds (`>= 60`) | `28800` |
| `SESSION_COOKIE_SECURE` | Set `true` when serving over HTTPS | `false` |
| `AUTH_RATE_LIMIT_PER_MINUTE` | Max auth attempts per IP per channel per minute | `10` |
| `SUPER_ADMIN_USERNAME` | Initial Super Admin username for seeding | `admin` |
| `SUPER_ADMIN_EMAIL` | Initial Super Admin email for seeding | `admin@example.com` |
| `SUPER_ADMIN_PASSWORD` | Initial Super Admin password for seeding | — |
| `STORAGE_ROOT` | Local upload directory (relative paths resolve from project root) | `storage` |
| `PROFILE_PHOTO_MAX_BYTES` | Maximum upload size in bytes | `5242880` |

## API Endpoints

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/v1/health` | Public | API liveness check |
| `GET` | `/api/v1/health/db` | Public | Executes `SELECT 1` to verify PostgreSQL connectivity |
| `POST` | `/api/v1/auth/signup` | Public | Registers a student account (`student` role) with optional academic choices |
| `POST` | `/api/v1/auth/login` | Public | Authenticates active students by username/email + password and returns a JWT |
| `GET` | `/api/v1/auth/me` | Bearer JWT | Returns the authenticated student's public profile |

## Access Rules & RBAC

| Account Type | Admin Panel (`/admin`) | Student API (`/api/v1/auth/*`) |
| --- | --- | --- |
| Active Super Administrator (`super_admin`) | Full access (with self-protection guards) | Denied |
| Active Moderator (`moderator`) | Granted permissions only | Denied |
| Active Custom Staff Role | Granted permissions only | Denied |
| Active Student-only (`student`) | Denied | Allowed |
| Inactive / Pending / Suspended | Denied | Denied |

- Permission changes take effect on the next HTTP request because account status, roles, and permissions are reloaded from PostgreSQL per request.
- Protecting a new route with `Depends(require_permission("resource:action"))` automatically makes it discoverable by **Permissions > Refresh permissions** and `python -m scripts.refresh_permissions`.
- Default grants for a newly created `moderator` role: `users:read`, `roles:read`, `permissions:read`, `profiles:read`, and `profiles:update`.

## File Uploads & Storage

- Profile photos and university logos accept verified **JPG**, **PNG**, or **WebP** images up to `PROFILE_PHOTO_MAX_BYTES` (default 5 MB) and 20 million pixels.
- Files are saved under `storage/profile_photo/` and `storage/logo/` with generated keys; only relative keys (such as `logo/<uuid>.png`) are stored in PostgreSQL and exposed under `/storage/profile_photo/` and `/storage/logo/`.
- To switch to cloud/object storage later, implement the `FileStorage` protocol (`put`, `delete`, `url`) from `app/services/storage.py` and pass it to `create_application(file_storage=...)`.

## Project Structure

```text
NotoLoop-Engine/
├── app/
│   ├── main.py                  # FastAPI app factory, middleware, static & storage mounts
│   ├── core/                    # Settings, paths, security (bcrypt, JWT, rate limit), exceptions, responses
│   ├── db/                      # SQLAlchemy Base, timestamp mixins, async engine & session factory
│   ├── models/                  # User, UserProfile, Role, Permission, StudyLevel, University, Subject, EmailVerification
│   ├── schemas/                 # Pydantic request/response & admin validation schemas
│   ├── repositories/            # Eager-loading user queries
│   ├── services/                # Auth, profile validation, image storage, profile photo helpers
│   ├── permissions/             # Route permission discovery, dependencies, and access policies
│   ├── api/                     # API dependencies, bearer auth, and /api/v1 endpoints
│   ├── admin/
│   │   ├── dependencies.py      # CurrentAdmin, AdminDB, CSRF verification
│   │   ├── forms.py             # Form parsing & validation helpers
│   │   ├── router.py            # /admin router registration
│   │   ├── templating.py        # Jinja2 setup & redirect/render helpers
│   │   ├── routes/              # auth, dashboard, users, roles, permissions, analytics, setup, notes
│   │   └── services/            # Admin business logic & shared pagination helpers
│   ├── templates/
│   │   ├── admin/               # Admin page templates
│   │   └── components/          # Sidebar, forms, cards, pagination, icons, searchable select
│   └── static/                  # admin.css, admin.js, SVG icons & favicon
├── migrations/                  # Alembic environment and versioned migrations (0001–0003)
├── scripts/
│   ├── seed_initial_data.py     # Idempotent initial roles, permissions, and Super Admin seeder
│   └── refresh_permissions.py   # CLI permission discovery sync
├── storage/                     # Local upload directories (logo/, profile_photo/)
├── tests/                       # Async SQLite / unit test suite
├── .env.example                 # Example environment configuration
├── alembic.ini                  # Alembic configuration
├── pyproject.toml               # Ruff and djLint settings
├── pytest.ini                   # Pytest configuration
├── requirements.txt             # Runtime dependencies
└── requirements-dev.txt         # Runtime + dev/test/lint dependencies
```

## Database Migrations

```powershell
# Generate a new migration after updating models
.\venv\Scripts\python.exe -m alembic revision --autogenerate -m "describe change"

# Apply pending migrations and verify schema sync
.\venv\Scripts\python.exe -m alembic upgrade head
.\venv\Scripts\python.exe -m alembic current
.\venv\Scripts\python.exe -m alembic check
```

## Testing & Code Quality

Tests run against isolated async SQLite databases (`aiosqlite`) or mocked sessions and do not modify your configured PostgreSQL database.

```powershell
# Run test suite
.\venv\Scripts\python.exe -m pytest -q

# Verify installed dependency compatibility
.\venv\Scripts\python.exe -m pip check

# Lint & format Python code
.\venv\Scripts\python.exe -m ruff check --no-cache app scripts tests migrations
.\venv\Scripts\python.exe -m ruff format app scripts tests migrations

# Format Jinja templates
.\venv\Scripts\python.exe -m djlint app/templates --reformat
```
