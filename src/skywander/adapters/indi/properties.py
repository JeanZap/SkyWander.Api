"""INDI property vectors and their XML (protocol 1.7)."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from xml.sax.saxutils import escape, quoteattr


def _timestamp() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S")


@dataclass
class NumberElement:
    label: str
    value: float = 0.0
    minimum: float = 0.0
    maximum: float = 0.0
    step: float = 0.0
    format: str = "%g"


@dataclass
class TextElement:
    label: str
    value: str = ""


@dataclass
class SwitchElement:
    label: str
    on: bool = False


@dataclass
class _Vector:
    device: str
    name: str
    label: str
    group: str
    perm: str = "rw"
    state: str = "Idle"

    def _attributes(self, definition: bool, message: str | None) -> str:
        attrs = [f"device={quoteattr(self.device)}", f"name={quoteattr(self.name)}",
                 f"state={quoteattr(self.state)}", f"timestamp={quoteattr(_timestamp())}"]
        if definition:
            attrs += [f"label={quoteattr(self.label)}", f"group={quoteattr(self.group)}",
                      f"perm={quoteattr(self.perm)}", 'timeout="60"']
        if message:
            attrs.append(f"message={quoteattr(message)}")
        return " ".join(attrs)


@dataclass
class NumberVector(_Vector):
    elements: dict[str, NumberElement] = field(default_factory=dict)

    def define(self) -> str:
        body = "".join(
            f"<defNumber name={quoteattr(name)} label={quoteattr(e.label)} "
            f"format={quoteattr(e.format)} min=\"{e.minimum}\" max=\"{e.maximum}\" "
            f"step=\"{e.step}\">{e.value:.8f}</defNumber>"
            for name, e in self.elements.items()
        )
        return f"<defNumberVector {self._attributes(True, None)}>{body}</defNumberVector>"

    def set(self, message: str | None = None) -> str:
        body = "".join(
            f"<oneNumber name={quoteattr(name)}>{e.value:.8f}</oneNumber>"
            for name, e in self.elements.items()
        )
        return f"<setNumberVector {self._attributes(False, message)}>{body}</setNumberVector>"


@dataclass
class TextVector(_Vector):
    elements: dict[str, TextElement] = field(default_factory=dict)

    def define(self) -> str:
        body = "".join(
            f"<defText name={quoteattr(name)} label={quoteattr(e.label)}>"
            f"{escape(e.value)}</defText>"
            for name, e in self.elements.items()
        )
        return f"<defTextVector {self._attributes(True, None)}>{body}</defTextVector>"

    def set(self, message: str | None = None) -> str:
        body = "".join(
            f"<oneText name={quoteattr(name)}>{escape(e.value)}</oneText>"
            for name, e in self.elements.items()
        )
        return f"<setTextVector {self._attributes(False, message)}>{body}</setTextVector>"


@dataclass
class SwitchVector(_Vector):
    rule: str = "OneOfMany"
    elements: dict[str, SwitchElement] = field(default_factory=dict)

    def select(self, name: str | None) -> None:
        for element_name, element in self.elements.items():
            element.on = element_name == name

    @property
    def selected(self) -> str | None:
        return next((name for name, e in self.elements.items() if e.on), None)

    def define(self) -> str:
        body = "".join(
            f"<defSwitch name={quoteattr(name)} label={quoteattr(e.label)}>"
            f"{'On' if e.on else 'Off'}</defSwitch>"
            for name, e in self.elements.items()
        )
        attributes = self._attributes(True, None) + f" rule={quoteattr(self.rule)}"
        return f"<defSwitchVector {attributes}>{body}</defSwitchVector>"

    def set(self, message: str | None = None) -> str:
        body = "".join(
            f"<oneSwitch name={quoteattr(name)}>{'On' if e.on else 'Off'}</oneSwitch>"
            for name, e in self.elements.items()
        )
        return f"<setSwitchVector {self._attributes(False, message)}>{body}</setSwitchVector>"


Vector = NumberVector | TextVector | SwitchVector
