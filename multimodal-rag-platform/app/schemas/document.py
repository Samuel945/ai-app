from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

class ParsedDocument(BaseModel):
    source_path: str
    source_name: str
    source_type: str
    text: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)
    success: bool = True

class ParseResponse(BaseModel):
    ok: bool
    data: Optional[ParsedDocument] = None
    error: Optional[str] = None