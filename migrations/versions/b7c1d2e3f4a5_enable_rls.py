"""Enable row level security on every table (Supabase hardening).

Supabase exposes the public schema through its Data API. With RLS enabled and no policies, the
API's anon/authenticated roles can read nothing. The Flask app connects as the database owner,
which bypasses RLS, so the app is unaffected. Runs on PostgreSQL only.

Revision ID: b7c1d2e3f4a5
Revises: 0e1ffc34d66d
"""
from alembic import op
import sqlalchemy as sa

revision = "b7c1d2e3f4a5"
down_revision = "0e1ffc34d66d"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute("""
DO $$
DECLARE t text;
BEGIN
  FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
  END LOOP;
END $$;
""")


def downgrade():
    pass
