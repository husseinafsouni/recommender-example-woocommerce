# db/connection.py
from sqlalchemy import create_engine
import os
from urllib.parse import quote_plus

DEFAULT_CHARSET = "utf8mb4"

def _engine_from_url(url: str):
    return create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"charset": DEFAULT_CHARSET}
    )

def get_engine():
    """
    Returns a SQLAlchemy Engine.
    Prefer DATABASE_URL (full URL). Otherwise construct from DB_... env vars.

    Required when DATABASE_URL is not set:
      - DB_USER
      - DB_PASSWORD
      - DB_NAME

    Optional:
      - DB_HOST (default: localhost)
      - DB_PORT (default: 3306)
      - DB_DRIVER (default for MySQL: 'mysql+pymysql')
    """
    # 1) Prefer full URL (works well with platforms like Heroku)
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        return _engine_from_url(database_url)

    # 2) Otherwise read components
    user = os.getenv("DB_USER")
    password = os.getenv("DB_PASSWORD")
    dbname = os.getenv("DB_NAME")

    if not (user and password and dbname):
        raise RuntimeError(
            "Database configuration incomplete. Set DATABASE_URL or DB_USER, DB_PASSWORD, DB_NAME."
        )

    host = os.getenv("DB_HOST", "localhost")
    port = os.getenv("DB_PORT", "3306")
    driver = os.getenv("DB_DRIVER", "mysql+pymysql")  # change as needed

    # URL-encode password
    password_escaped = quote_plus(password)

    url = f"{driver}://{user}:{password_escaped}@{host}:{port}/{dbname}"
    return _engine_from_url(url)
