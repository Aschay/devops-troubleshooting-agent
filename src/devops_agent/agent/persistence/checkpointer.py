from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from sqlalchemy.engine import make_url
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from devops_agent.core.config import settings


@asynccontextmanager
async def create_checkpointer() -> AsyncIterator[AsyncPostgresSaver]:
    # Convert SQLAlchemy's URL dialect to a native Psycopg connection URL.
    database_url = make_url(settings.postgres_database_url)
    connection_string = database_url.set(
        drivername="postgresql"
    ).render_as_string(hide_password=False)

    async with AsyncPostgresSaver.from_conn_string(
        connection_string
    ) as checkpointer:
        await checkpointer.setup()
        yield checkpointer