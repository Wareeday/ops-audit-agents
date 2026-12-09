from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_base_url: str = "http://localhost:8000/v1"
    llm_model: str = "Qwen/Qwen2.5-14B-Instruct-AWQ"
    llm_api_key: str = "EMPTY"
    llm_temperature: float = 0.0

    database_url: str = "postgresql://ops:ops@localhost:5432/opsaudit"

    mcp_server_url: str = ""  # empty -> spawn bundled server over stdio
    mcp_server_path: str = "mcp_servers/ops_tools_server.py"

    operator_api_key: str = "dev-operator-key"
    approver_api_key: str = "dev-approver-key"

    max_tool_steps: int = 6


@lru_cache
def get_settings() -> Settings:
    return Settings()
