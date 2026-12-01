#!/usr/bin/env bash

set -euo pipefail

# -----------------------------------------------------------------------------
# Akita development environment setup
#
# This script:
#   1. Checks for PostgreSQL
#   2. Installs PostgreSQL development headers
#   3. Builds and installs pgvector
#   4. Initializes the Akita database schema
#
# Assumptions:
#   - Ubuntu/Debian
#   - PostgreSQL is installed locally
#   - pgvector is installed from source
# -----------------------------------------------------------------------------

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PGVECTOR_VERSION="v0.8.6"
PGVECTOR_DIR="/tmp/pgvector"

echo "==> Akita setup"
echo "    Project root: ${PROJECT_ROOT}"
echo

# -----------------------------------------------------------------------------
# Check PostgreSQL
# -----------------------------------------------------------------------------

if ! command -v psql >/dev/null 2>&1; then
    echo "ERROR: PostgreSQL (psql) is not installed."
    echo
    echo "Install PostgreSQL first, then run this script again."
    exit 1
fi

PG_VERSION="$(psql --version | sed -E 's/.* ([0-9]+)\..*/\1/')"

echo "==> PostgreSQL version: ${PG_VERSION}"

# -----------------------------------------------------------------------------
# Install PostgreSQL development headers
# -----------------------------------------------------------------------------

echo "==> Installing PostgreSQL development package"

sudo apt-get update
sudo apt-get install -y "postgresql-server-dev-${PG_VERSION}"

# -----------------------------------------------------------------------------
# Check build dependencies
# -----------------------------------------------------------------------------

echo "==> Installing build dependencies"

sudo apt-get install -y \
    build-essential \
    git

# -----------------------------------------------------------------------------
# Clone pgvector
# -----------------------------------------------------------------------------

if [ -d "${PGVECTOR_DIR}/.git" ]; then
    echo "==> pgvector repository already exists"

    cd "${PGVECTOR_DIR}"

    git fetch --tags

    git checkout "${PGVECTOR_VERSION}"
else
    echo "==> Cloning pgvector ${PGVECTOR_VERSION}"

    rm -rf "${PGVECTOR_DIR}"

    git clone \
        --branch "${PGVECTOR_VERSION}" \
        --depth 1 \
        https://github.com/pgvector/pgvector.git \
        "${PGVECTOR_DIR}"

    cd "${PGVECTOR_DIR}"
fi

# -----------------------------------------------------------------------------
# Build and install pgvector
# -----------------------------------------------------------------------------

echo "==> Building pgvector ${PGVECTOR_VERSION}"

make clean
make

echo "==> Installing pgvector"

sudo make install

# -----------------------------------------------------------------------------
# Initialize database
# -----------------------------------------------------------------------------

echo
echo "==> pgvector installed successfully"
echo

DB_NAME="$(uv run python -c 'from akita.config import database; print(database["name"])')"
DB_USER="$(uv run python -c 'from akita.config import database; print(database["user"])')"
DB_HOST="$(uv run python -c 'from akita.config import database; print(database["host"])')"
DB_PORT="$(uv run python -c 'from akita.config import database; print(database["port"])')"

echo "==> Initializing database: ${DB_NAME}"

# Create the database if it doesn't exist.
if ! sudo -u postgres psql -tAc \
    "SELECT 1 FROM pg_database WHERE datname='${DB_NAME}'" \
    | grep -q 1; then

    echo "    Creating database ${DB_NAME}"
    sudo -u postgres createdb "${DB_NAME}"
else
    echo "    Database ${DB_NAME} already exists"
fi

# Run the project's database schema.
echo "==> Applying database schema"

sudo -u postgres psql \
    --dbname="${DB_NAME}" \
    --file="${PROJECT_ROOT}/src/akita/ingest/init_db.sql"

echo
echo "==> Setup complete!"
echo
echo "PostgreSQL: ${PG_VERSION}"
echo "pgvector:   ${PGVECTOR_VERSION}"
echo "Database:   ${DB_NAME}"
echo
