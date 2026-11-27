from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings

# Preserve existing PostgreSQL links while selecting the asyncpg driver.
database_url = make_url(settings.DATABASE_URL.get_secret_value())
if database_url.drivername not in {
    "postgres",
    "postgresql",
    "postgresql+psycopg",
    "postgresql+asyncpg",
}:
    raise ValueError("DATABASE_URL must be a PostgreSQL connection URL")
database_url = database_url.set(drivername="postgresql+asyncpg")
# asyncpg calls the provider's sslmode connection option 'ssl'.
if "sslmode" in database_url.query:
    query = dict(database_url.query)
    query["ssl"] = query.pop("sslmode")
    database_url = database_url.set(query=query)

# Creating the engine does not connect yet. Queries open pooled connections.
engine = create_async_engine(
    database_url,
    pool_pre_ping=True,
    hide_parameters=True,
    connect_args={"timeout": 5, "command_timeout": 30},
)

AsyncSessionLocal = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
