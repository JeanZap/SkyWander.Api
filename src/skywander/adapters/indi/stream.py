"""Incremental parser for the INDI XML stream (a sequence of top-level elements)."""

import xml.etree.ElementTree as ET


class XmlStreamParser:
    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self._parser = ET.XMLPullParser(events=("start", "end"))
        self._parser.feed("<stream>")
        self._depth = 0

    def feed(self, text: str) -> list[ET.Element]:
        """Return the top-level elements completed by `text`."""
        try:
            self._parser.feed(text)
            completed: list[ET.Element] = []
            for event, element in self._parser.read_events():
                if event == "start":
                    self._depth += 1
                    continue
                self._depth -= 1
                if self._depth == 1:
                    completed.append(element)
            return completed
        except ET.ParseError:
            self._reset()  # malformed input: start over with the next element
            return []
