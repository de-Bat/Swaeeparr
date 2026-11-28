from fastapi import APIRouter, FastAPI

from sweeparr import __version__

API_PREFIX = "/api/v1"


def create_app() -> FastAPI:
    app = FastAPI(title="Sweeparr")

    system = APIRouter(prefix="/system", tags=["system"])

    @system.get("/status")
    def status() -> dict[str, str]:
        return {"appName": "Sweeparr", "version": __version__}

    app.include_router(system, prefix=API_PREFIX)
    return app


app = create_app()
