from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional

from harnessexchange.models import Message, Session


class Harness(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        ...

    @property
    @abstractmethod
    def session_dir(self) -> Path:
        ...

    @abstractmethod
    def list_sessions(self, limit: int = 15) -> list[Session]:
        ...

    @abstractmethod
    def read_session(self, session_id: str) -> Optional[tuple[Session, list[Message]]]:
        ...

    @abstractmethod
    def write_session(self, session: Session, messages: list[Message]) -> str:
        ...
