from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.config import config

sync_url = config.db_config.DATABASE_URL.replace("+asyncpg", "+psycopg2")

sync_engine = create_engine(sync_url)
SyncSession = sessionmaker(sync_engine, expire_on_commit=False)