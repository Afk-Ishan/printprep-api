from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./local.db"
    jwt_secret: str
    access_token_expire_minutes: int = 60
    max_upload_mb: int = 10


settings = Settings()