
from fastapi import FastAPI

app = FastAPI(
    title="DevOps Troubleshooting Agent",
    description="Alert-driven multi-agent DevOps troubleshooting system.",
    version="0.1.0",
)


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
