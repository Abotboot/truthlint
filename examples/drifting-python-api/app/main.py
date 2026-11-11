from fastapi import FastAPI

from app.api.users import router
from app.config import settings

app = FastAPI(title="Drift API", debug=settings.debug)
app.include_router(router)
