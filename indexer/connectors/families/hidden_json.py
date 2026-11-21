"""Hidden JSON family: the career site's own background API (GraphQL or search),
sometimes behind a token or a lookup step."""

from __future__ import annotations

from typing import ClassVar

from indexer.connectors.base import Connector


class HiddenJsonConnector(Connector):
    family: ClassVar[str] = "hidden_json"
