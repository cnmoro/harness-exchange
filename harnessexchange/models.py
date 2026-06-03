from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Message:
    role: str
    content: str
    timestamp: int
    metadata: dict = field(default_factory=dict)


@dataclass
class Session:
    id: str
    title: str
    cwd: str
    created_at: int
    updated_at: int
    project: str = ""
    agent: str = ""
    model: str = ""
    first_message_preview: str = ""
    last_message_preview: str = ""
    metadata: dict = field(default_factory=dict)
