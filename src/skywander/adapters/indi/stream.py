"""Incremental parser for the INDI XML stream (a sequence of top-level elements)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterator
from typing import cast


class XmlStreamParser:
    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self._parser: ET.XMLPullParser[ET.Element] = ET.XMLPullParser(events=("start", "end"))
        self._parser.feed("<stream>")
        self._depth = 0

    def feed(self, text: str) -> list[ET.Element]:
        """Return the top-level elements completed by `text`."""
        try:
            self._parser.feed(text)
            completed: list[ET.Element] = []
            events = cast(Iterator[tuple[str, object]], self._parser.read_events())
            for event, item in events:
                if event == "start":
                    self._depth += 1
                    continue
                self._depth -= 1
                if self._depth == 1 and isinstance(item, ET.Element):
                    completed.append(item)
            return completed
        except ET.ParseError:
            self._reset()  # malformed input: start over with the next element
            return []
