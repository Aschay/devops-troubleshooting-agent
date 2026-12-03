from contextlib import asynccontextmanager

from fastapi import FastAPI

from devops_agent.api.alerts import router as alerts_router
from devops_agent.integrations.telegram_bot import (
    start_telegram_bot,
    stop_telegram_bot,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await start_telegram_bot()
    yield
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