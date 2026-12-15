"""SVG -> PNG im Kindprozess (aufgerufen von convert._svg_to_png). Lädt bewusst nur cairosvg, damit der
Prozess schnell startet; die Zeitgrenze setzt der Elternprozess."""

import sys

import cairosvg


def render(data: bytes, ow: int, oh: int) -> bytes:
    """unsafe=False: keine XML-Entities, und cairosvg (>= 2.8) lädt externe Verweise nicht,
    sondern nur data:-URLs (cairosvg.url.safe_fetch). Version ist gepinnt, Test prüft es."""
    return cairosvg.svg2png(bytestring=data, unsafe=False, output_width=ow, output_height=oh,
                            parent_width=ow, parent_height=oh)


def main() -> None:
    ow, oh = int(sys.argv[2]), int(sys.argv[3])
    sys.stdout.buffer.write(render(sys.stdin.buffer.read(), ow, oh))
