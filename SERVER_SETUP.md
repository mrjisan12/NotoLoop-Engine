# NotoLoop Engine — Server Deployment & Setup Guide

Complete step-by-step guide to deploy **NotoLoop-Engine** (FastAPI + PostgreSQL + Alembic + Jinja2 Admin Panel) on a production Linux server (Ubuntu 22.04 / 24.04).

---

## 1. System Prerequisites

Update packages and install Python, PostgreSQL, Nginx, and build tools:

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-venv python3-pip postgresql postgresql-contrib nginx git curl
```

Verify versions:

```bash
python3 --version   # Python 3.11+ recommended (3.12/3.13 supported)
psql --version      # PostgreSQL 14+
```

---

## 2. Create PostgreSQL Database & User

Switch to the `postgres` user and create a dedicated database and role:

```bash
sudo -u postgres psql
```

Inside `psql`:

```sql
CREATE USER notoloop_user WITH PASSWORD 'STRONG_DB_PASSWORD';
CREATE DATABASE notoloop OWNER notoloop_user;
GRANT ALL PRIVILEGES ON DATABASE notoloop TO notoloop_user;
\q
```

---

## 3. Clone Project & Install Dependencies

```bash
sudo mkdir -p /var/www/notoloop
sudo chown -R $USER:$USER /var/www/notoloop
cd /var/www/notoloop

git clone <YOUR_REPO_URL> NotoLoop-Engine
cd NotoLoop-Engine

python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

> **Note:** `requirements.txt` includes `pymupdf` (for rendering real PDF thumbnails & watermarked preview pages) and `pillow` (for image validation/processing).

---

## 4. Configure Production `.env`

Copy `.env.example` and generate two **distinct** 64-char hex secrets:

```bash
cp .env.example .env
python3 -c "import secrets; print('SECRET_KEY=' + secrets.token_hex(32)); print('ADMIN_SESSION_SECRET=' + secrets.token_hex(32))"
```

Edit `.env` (`nano .env`) with production values:

```dotenv
PROJECT_NAME="NotoLoop Engine"
VERSION=1.0.0
API_V1_STR=/api/v1
ENVIRONMENT=production

# PostgreSQL (asyncpg)
DATABASE_URL="postgresql+asyncpg://notoloop_user:STRONG_DB_PASSWORD@127.0.0.1:5432/notoloop"

# Security (must be >= 32 chars and DIFFERENT from each other)
SECRET_KEY="<GENERATED_SECRET_1>"
ADMIN_SESSION_SECRET="<GENERATED_SECRET_2>"
API_TOKEN="<STRONG_CLIENT_API_TOKEN>"

# Production HTTPS cookie requirement (required when ENVIRONMENT=production)
SESSION_COOKIE_SECURE=true
ADMIN_SESSION_MAX_AGE=28800
ACCESS_TOKEN_EXPIRE_MINUTES=30
REFRESH_TOKEN_EXPIRE_DAYS=7
OTP_EXPIRE_MINUTES=10
OTP_RESEND_COOLDOWN_SECONDS=45
AUTH_RATE_LIMIT_PER_MINUTE=10

# Frontend domain(s) allowed by CORS
CORS_ORIGINS=["https://notoloop.com","https://www.notoloop.com"]

# SMTP Email (e.g. Gmail App Password)
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME="your-email@gmail.com"
SMTP_PASSWORD="your-gmail-app-password"
SMTP_FROM_EMAIL="your-email@gmail.com"
SMTP_FROM_NAME="NotoLoop"
SMTP_USE_TLS=true
EMAIL_ENABLED=true

# Initial Super Admin bootstrap credentials
SUPER_ADMIN_USERNAME=admin
SUPER_ADMIN_EMAIL=admin@notoloop.com
SUPER_ADMIN_PASSWORD="STRONG_ADMIN_PASSWORD"

# Local file storage & upload limits
STORAGE_ROOT=storage
PROFILE_PHOTO_MAX_BYTES=5242880
RESOURCE_PDF_MAX_BYTES=26214400
```

> **Validation Rules (`app/core/config.py`):**
> - `SECRET_KEY` and `ADMIN_SESSION_SECRET` must each be at least 32 characters and **cannot** be identical.
> - When `ENVIRONMENT=production`, `SESSION_COOKIE_SECURE` **must** be `true` (requires HTTPS in front via Nginx).

---

## 5. Run Database Migrations

Apply all Alembic migrations (`0001` through `0013`):

```bash
cd /var/www/notoloop/NotoLoop-Engine
source venv/bin/activate
alembic upgrade head
```

Verify current revision:

```bash
alembic current
```

---

## 6. Seed Initial Data (Roles, Permissions, Catalog & Super Admin)

Run the idempotent seed script:

```bash
python -m scripts.seed_initial_data
```

This creates/syncs:
- **All Permissions** (users, roles, permissions, profiles, study_levels, institutions, subjects, document_types, referral_codes, notes, stores, reviews, withdrawals)
- **Built-in Roles:** `super_admin` (all permissions), `moderator`, `student` (default)
- **Super Admin User** from `.env` (`is_active=True`, `is_verified=True`, `is_profile_approved=True`)
- **Referral Codes:** `NOTO50`, `NOTOFREE`
- **Academic Catalog:** 5 Study Levels, 5 Document Types, 14 Subjects, and baseline Institutions

> **Safe to re-run:** Re-running `python -m scripts.seed_initial_data` after future updates will add any new permissions to `super_admin` and missing catalog items without overwriting your existing edits or passwords.

---

## 7. Prepare Storage Directory

Ensure the `storage` directory exists and is writable by the service user (e.g. `www-data` or your deploy user):

```bash
mkdir -p /var/www/notoloop/NotoLoop-Engine/storage
sudo chown -R www-data:www-data /var/www/notoloop/NotoLoop-Engine/storage
```

---

## 8. Create Systemd Service

Create `/etc/systemd/system/notoloop-api.service`:

```ini
[Unit]
Description=NotoLoop Engine FastAPI Service
After=network.target postgresql.service

[Service]
User=www-data
Group=www-data
WorkingDirectory=/var/www/notoloop/NotoLoop-Engine
Environment="PATH=/var/www/notoloop/NotoLoop-Engine/venv/bin"
EnvironmentFile=/var/www/notoloop/NotoLoop-Engine/.env
ExecStart=/var/www/notoloop/NotoLoop-Engine/venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 2 --proxy-headers --forwarded-allow-ips="*"
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Enable and start the service:

```bash
sudo systemctl daemon-reload
sudo systemctl enable notoloop-api
sudo systemctl start notoloop-api
sudo systemctl status notoloop-api
```

---

## 9. Configure Nginx Reverse Proxy & SSL (HTTPS)

Create `/etc/nginx/sites-available/notoloop-api`:

```nginx
server {
    listen 80;
    server_name api.notoloop.com;

    # Allow PDF uploads up to 25MB+ and image uploads
    client_max_body_size 30M;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }
}
```

Enable site, test config, and issue SSL certificate with Certbot:

```bash
sudo ln -s /etc/nginx/sites-available/notoloop-api /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx

# Install Certbot and enable HTTPS
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d api.notoloop.com
```

---

## 10. Post-Deploy Verification & Common Commands

### Verify Endpoints
- **Health Check:** `curl -i https://api.notoloop.com/api/v1/health`
- **Admin Panel:** `https://api.notoloop.com/admin` (sign in with `SUPER_ADMIN_USERNAME` and `SUPER_ADMIN_PASSWORD`)
- **Swagger / OpenAPI Docs:** `https://api.notoloop.com/docs`

### Deploying Future Updates

```bash
cd /var/www/notoloop/NotoLoop-Engine
git pull origin main
source venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
python -m scripts.seed_initial_data
sudo systemctl restart notoloop-api
```

### View Live Logs

```bash
sudo journalctl -u notoloop-api -f
```
