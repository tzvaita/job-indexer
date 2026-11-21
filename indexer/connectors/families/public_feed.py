"""Public feed family: one JSON or XML endpoint lists every job for an employer."""

from __future__ import annotations

from typing import ClassVar

from indexer.connectors.base import Connector


class PublicFeedConnector(Connector):
    family: ClassVar[str] = "public_feed"
