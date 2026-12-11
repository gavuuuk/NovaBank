from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict


class DbConfig(BaseSettings):
    DATABASE_URL: str

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


class RedisConfig(BaseSettings):
    REDIS_URL: str

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


class AuthConfig(BaseSettings):
    ALGORITHM: str
    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


class Config(BaseModel):
    db_config: DbConfig = DbConfig()
    redis_config: RedisConfig = RedisConfig()
    auth_config: AuthConfig = AuthConfig()


config = Config()