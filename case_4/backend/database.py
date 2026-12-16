import os
from collections.abc import Iterator
from functools import cache

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, URL
from sqlalchemy.orm import Session

load_dotenv()


def get_database_url() -> URL:
    host = os.getenv("DB_HOST", "localhost")
    database = os.getenv("DB_NAME", "zunami_dev")
    user = os.getenv("DB_USER", "postgres")
    password = os.getenv("DB_PASSWORD", "")
    required = {
        "DB_HOST": host,
        "DB_NAME": database,
        "DB_USER": user,
        "DB_PASSWORD": password,
    }
    missing = [name for name, value in required.items() if not value.strip()]
    if missing:
        raise ValueError(f"Задайте непустые параметры PostgreSQL: {', '.join(missing)}")

    try:
        port = int(os.getenv("DB_PORT", "5432"))
    except ValueError:
        raise ValueError("DB_PORT должен быть целым числом от 1 до 65535") from None
    if not 1 <= port <= 65535:
        raise ValueError("DB_PORT должен быть целым числом от 1 до 65535")

    return URL.create(
        drivername="postgresql+psycopg",
        username=user,
        password=password,
        host=host,
        port=port,
        database=database,
    )


@cache
def get_engine() -> Engine:
    return create_engine(
        get_database_url(),
        connect_args={"connect_timeout": 3, "options": "-ctimezone=UTC"},
        pool_pre_ping=True,
        pool_timeout=3,
        hide_parameters=True,
    )


def SessionLocal() -> Session:
    return Session(get_engine())


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session
