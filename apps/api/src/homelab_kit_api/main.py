"""FastAPI app on :8150. Wiring only: startup, feature routers, health, CORS, the web UI.

No business logic: that lives in ``homelab_kit.features``.

Run::

    homelab-kit-api                         # or: uvicorn homelab_kit_api.main:app --port 8150
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from homelab_kit.core.config import AppConfig, get_config
from homelab_kit.core.db import ping
from homelab_kit.core.lifecycle import shutdown, startup
from homelab_kit.core.web import current_app
from homelab_kit.features.users.auth import CSRF_HEADER, CURRENT_USER, check_exposure


def create_app(cfg: AppConfig | None = None) -> FastAPI:
    """Build the FastAPI app for ``cfg`` (the process config by default)."""
    cfg = cfg or get_config()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Start the app on boot and close it on shutdown."""
        app.state.app = await startup(cfg)
        try:
            check_exposure(app.state.app)
        except RuntimeError:
            await shutdown(app.state.app)
            raise
        try:
            yield
        finally:
            await shutdown(app.state.app)

    app = FastAPI(title=cfg.app_name, version="0.1.0", lifespan=lifespan)
    install_cors(app, cfg)

    from homelab_kit.features import routers

    for router in routers():
        app.include_router(router)

    @app.get("/livez")
    async def livez() -> dict:
        """Say the process is up; no sign-in, no detail."""
        return {"ok": True}

    @app.get("/health", dependencies=[CURRENT_USER])
    async def health(request: Request) -> dict:
        """Report the database, the environment and the registered job kinds."""
        running = current_app(request)
        try:
            ping(running.engine)
            database = "ok"
        except Exception as exc:  # noqa: BLE001 - report any database failure
            database = f"error: {exc}"
        return {"ok": database == "ok", "env": running.cfg.env, "database": database,
                "jobs": running.jobs.kinds()}

    mount_web(app, cfg.paths.web_dist)
    return app


def install_cors(app: FastAPI, cfg: AppConfig) -> bool:
    """Allow browsers on ``cors_origins`` to call the API; returns whether any are set.

    Not needed when the API serves the web UI or Vite proxies to it (one origin). Cross-origin callers (the mobile
    apps) sign in with a bearer token, so cookies are never allowed across origins.
    """
    if not cfg.cors_origins:
        return False
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(CORSMiddleware, allow_origins=cfg.cors_origins,
                       allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
                       allow_headers=["Authorization", "Content-Type", CSRF_HEADER])
    return True


def mount_web(app: FastAPI, dist: Path) -> bool:
    """Serve the built web UI at ``/`` when it exists; API routes win. Returns whether it mounted."""
    from fastapi.staticfiles import StaticFiles

    if not (dist / "index.html").is_file():
        return False
    app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return True


app = create_app()


def main() -> None:
    """Run the API with uvicorn on the configured host and port."""
    import uvicorn

    cfg = get_config()
    uvicorn.run("homelab_kit_api.main:app", host=cfg.api_host, port=cfg.api_port)


if __name__ == "__main__":
    main()
