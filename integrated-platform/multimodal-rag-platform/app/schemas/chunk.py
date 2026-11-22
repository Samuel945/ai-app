from __future__ import annotations

from typing import Any, Dict
from pydantic import BaseModel, Field

class ChunkRecord(BaseModel):
    chunk_id: str
    source_path: str
    source_name: str
    source_type: str
    chunk_index: int
    text: str
    start_char: int = 0
    end_char: int = 0
    metadata: Dict[str, Any] = Field(default_factory=dict)