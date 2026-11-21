"""Templated HTML family: the same page template for every employer, read with parsel."""

from __future__ import annotations

from typing import ClassVar

from indexer.connectors.base import Connector


class HtmlTemplateConnector(Connector):
    family: ClassVar[str] = "html_template"
