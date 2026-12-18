"""One-off migration for AI anomaly columns on the ``reports`` table.

``Base.metadata.create_all`` only creates missing tables; it does not add new
columns to a table that already exists. This script brings an older database
(created before the AI integration) up to date.

Run once from the ``backend`` directory:

    python -m app.db.migrate_ai_columns

The statements are idempotent, so it is safe to run more than once.
"""

import asyncio
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import settings

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

STATEMENTS = [
    "ALTER TABLE reports ADD COLUMN IF NOT EXISTS anomaly_reasons JSON",
    "ALTER TABLE reports ADD COLUMN IF NOT EXISTS scoring_status VARCHAR(30)",
    "ALTER TABLE reports ADD COLUMN IF NOT EXISTS model_version VARCHAR(20)",
    "ALTER TABLE reports ADD COLUMN IF NOT EXISTS model_score DOUBLE PRECISION",
    "ALTER TABLE reports ADD COLUMN IF NOT EXISTS model_threshold DOUBLE PRECISION",
    # Keep data from the old single-reason column, if it exists.
    """
    DO $$
    BEGIN
        IF EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_name = 'reports'
              AND column_name = 'anomaly_reason'
        ) THEN
            UPDATE reports
            SET anomaly_reasons = json_build_array(
                json_build_object('code', 'LEGACY', 'message', anomaly_reason)
            )
            WHERE anomaly_reasons IS NULL
              AND anomaly_reason IS NOT NULL
              AND anomaly_reason <> '';
        END IF;
    END
    $$;
    """,
]


def _async_database_url(url: str) -> str:
    """Make sure SQLAlchemy uses the async psycopg driver."""
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    return url


async def main() -> None:
    engine = create_async_engine(_async_database_url(settings.database_url))
    print(f"[*] Target database: {engine.url.host}/{engine.url.database}")

    async with engine.begin() as conn:
        for statement in STATEMENTS:
            await conn.execute(text(statement))

    await engine.dispose()
    print("[+] AI anomaly columns are up to date.")


if __name__ == "__main__":
    asyncio.run(main())
