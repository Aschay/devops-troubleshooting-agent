
import asyncio
import sys

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from devops_agent.core.config import settings
from devops_agent.database.services import incident_service as incident_service_module


def pytest_asyncio_loop_factories():
    if sys.platform == "win32":
        return {"windows-selector": asyncio.SelectorEventLoop}

    return {"default": asyncio.new_event_loop}


@pytest_asyncio.fixture
async def test_engine():
    if not settings.postgres_database_url:
        raise RuntimeError("PostgreSQL database URL is not configured")

    # Tests must always use dev_test_db, never the application database.
    database_url = make_url(settings.postgres_database_url)
    test_database_url = database_url.set(database="dev_test_db")

    engine = create_async_engine(
        test_database_url,
        pool_pre_ping=True,
    )

    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def db_connection(test_engine):
    """Provide one isolated transaction against dev_test_db."""
    async with test_engine.connect() as connection:
        transaction = await connection.begin()

        try:
            result = await connection.execute(
                text("SELECT current_database()")
            )
            database_name = result.scalar_one()

            if database_name != "dev_test_db":
                raise RuntimeError(
                    f"Tests must use dev_test_db, not {database_name!r}"
                )

            yield connection

        finally:
            if transaction.is_active:
                await transaction.rollback()


@pytest.fixture
def db_session_factory(db_connection):
    """Create sessions that use savepoints inside the test transaction."""
    return async_sessionmaker(
        bind=db_connection,
        class_=AsyncSession,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )


@pytest_asyncio.fixture
async def db_session(db_session_factory):
    """Provide a database session for direct integration-test queries."""
    async with db_session_factory() as session:
        yield session


@pytest.fixture
def incident_service_factory(
    db_session_factory,
    monkeypatch,
):
    """Make IncidentService use the isolated test database."""
    monkeypatch.setattr(
        incident_service_module,
        "AsyncSessionFactory",
        db_session_factory,
    )

    return incident_service_module.IncidentService
