from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "multimodal-rag-platform"
    app_env: str = "dev"
    app_host: str = "0.0.0.0"
    app_port: int = 8000

    data_dir: str = "data"
    upload_dir: str = "data/uploads"
    parsed_dir: str = "data/parsed"
    chunk_dir: str = "data/chunks"
    index_dir: str = "data/index"

    embedding_model: str = "BAAI/bge-m3"
    rerank_model: str = "BAAI/bge-reranker-base"

    vector_store: str = "chroma"
    chunk_size: int = 800
    chunk_overlap: int = 120
    top_k: int = 5

    @property
    def data_path(self) -> Path:
        return Path(self.data_dir)

    @property
    def upload_path(self) -> Path:
        return Path(self.upload_dir)

    @property
    def parsed_path(self) -> Path:
        return Path(self.parsed_dir)

    @property
    def chunk_path(self) -> Path:
        return Path(self.chunk_dir)

    @property
    def index_path(self) -> Path:
        return Path(self.index_dir)

settings = Settings()