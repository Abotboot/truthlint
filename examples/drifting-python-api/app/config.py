import os
from dataclasses import dataclass


@dataclass
class Settings:
    database_url: str = os.environ["DATABASE_URL"]
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    jwt_secret: str = os.environ["JWT_SECRET"]
    debug: bool = os.getenv("DEBUG", "0") == "1"


settings = Settings()
