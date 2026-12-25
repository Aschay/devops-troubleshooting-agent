import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from devops_agent.agent.coordinator_agent import create_coordinator_agent
from devops_agent.agent.persistence.checkpointer import create_checkpointer
from devops_agent.api.alerts import (
    recover_running_investigations,
)
from devops_agent.api.alerts import (
    router as alerts_router,
)
from devops_agent.core.config import settings
from devops_agent.database.engine import close_database
from devops_agent.integrations.telegram_bot import (
    start_telegram_bot,
    stop_telegram_bot,
)
from devops_agent.services.notification_dispatcher import (
    NotificationDispatcher,
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with create_checkpointer() as checkpointer:
        app.state.coordinator = await create_coordinator_agent(checkpointer)

        dispatcher = NotificationDispatcher()
        dispatcher_task: asyncio.Task | None = None

        try:
            await start_telegram_bot()

            dispatcher_task = asyncio.create_task(
                dispatcher.run(),
                name="notification-dispatcher",
            )

            recovered_count = await recover_running_investigations(
                app.state.coordinator,
                checkpointer,
            )

            logger.info(
                "Startup recovery finalized %d investigations",
                recovered_count,
            )

            yield

        finally:
            if dispatcher_task is not None:
                await dispatcher.stop()
                await dispatcher_task

            await close_database()
            await stop_telegram_bot()


app = FastAPI(
    title="DevOps Troubleshooting Agent",
    description="Alert-driven multi-agent DevOps troubleshooting system.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health", tags=["Health"], include_in_schema=False)
async def health_check():
    return {"status": "healthy"}


app.include_router(alerts_router)


def main() -> None:
    import uvicorn

    uvicorn.run(
        "devops_agent.main:app",
        host="0.0.0.0",
        port=8888,
        reload=settings.reload,
    )


if __name__ == "__main__":
    main()
