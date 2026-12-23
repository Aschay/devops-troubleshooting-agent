from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession

from devops_agent.database.engine import AsyncSessionFactory


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionFactory() as session:
        yield session
