"""Single local founder-facing chat interface; existing engines remain unchanged."""
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from comparison_chat import router
app=FastAPI(title='WEMATCH conversation comparison')
app.include_router(router)
@app.get('/')
def home():return RedirectResponse('/comparison')
@app.get('/health')
def health():return {'status':'ok'}
