
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from devops_agent.api.alerts import (
    recover_running_investigations,
    router as alerts_router,
)
from devops_agent.agent.coordinator_agent import create_coordinator_agent
from devops_agent.agent.persistence.checkpointer import create_checkpointer
from devops_agent.integrations.telegram_bot import (
    start_telegram_bot,
    stop_telegram_bot,
)


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with create_checkpointer() as checkpointer:
        app.state.coordinator = await create_coordinator_agent(checkpointer)

        recovered_count = await recover_running_investigations(
            app.state.coordinator,
            checkpointer,
        )

        logger.info(
            "Startup recovery finalized %d investigations",
            recovered_count,
        )

        await start_telegram_bot()

        try:
            yield
        finally:
            await stop_telegram_bot()


app = FastAPI(
    title="DevOps Troubleshooting Agent",
    description="Alert-driven multi-agent DevOps troubleshooting system.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(alerts_router)


@app.get("/health", tags=["Health"])
async def health_check():
    return {"status": "healthy"}


def main() -> None:
    import uvicorn

    uvicorn.run(
        "devops_agent.main:app",
        host="0.0.0.0",
        port=8888,
        reload=True,
    )


if __name__ == "__main__":
    main()
