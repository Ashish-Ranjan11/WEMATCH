"""Public founder demonstration; intentionally excludes local chat/write routes."""
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from case_study import router as case_router
from public_demo import app as replay_app

app = FastAPI(title="WEMATCH | Engineering demonstration", docs_url=None,
              redoc_url=None, openapi_url=None)
app.include_router(case_router)
# Register only the controlled replay endpoints and static legacy page.
for route in replay_app.routes:
    if getattr(route, "path", "") in {
        "/health", "/api/replay", "/api/delivery/replay",
        "/api/delivery/goal-replay", "/api/delivery/counterfactual", "/legacy-replay",
    }:
        app.router.routes.append(route)

@app.get("/", include_in_schema=False)
def home():
    return FileResponse(Path(__file__).resolve().parent / "static" / "home.html", media_type="text/html")

@app.get("/presentation", include_in_schema=False)
def presentation():
    return FileResponse(Path(__file__).resolve().parent / "static" / "delivery.html")


from assistant_api import router as assistant_router
app.include_router(assistant_router)


from conversation_assistant import router as conversation_router
app.include_router(conversation_router)
