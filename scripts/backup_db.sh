#!/usr/bin/env bash
# Full logical backup of the Supabase database to a local file (run on your Mac).
# Needs PostgreSQL client tools (brew install libpq) and DATABASE_URL in your environment.
# Keep the output private: it contains school accounts (password hashes) and research data.
set -euo pipefail
: "${DATABASE_URL:?Set DATABASE_URL first}"
out="ccf-$(date +%Y%m%d-%H%M).dump"
pg_dump --format=custom --no-owner --no-privileges "$DATABASE_URL" -f "$out"
echo "Backup written to $out"
