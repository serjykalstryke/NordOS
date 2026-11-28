"""Keep the approved vector marks and let the active palette draw the resin."""
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

svg = "http://www.w3.org/2000/svg"
ET.register_namespace("", svg)
output = Path(sys.argv[1])
output.mkdir(parents=True, exist_ok=True)
for source in map(Path, sys.argv[2:]):
    tree = ET.parse(source)
    mark = tree.getroot().find(f"{{{svg}}}g")
    if mark is None:
        raise ValueError(f"Missing window glyph in {source}")
    # The master places its glyph about (24,21) within the complete button.
    # This viewBox crops only the backing plate, retaining its stroke geometry.
    mask = ET.Element(f"{{{svg}}}svg", {"viewBox": "12 9 24 24", "width": "24", "height": "24"})
    mark.set("stroke", "#ffffff")
    mask.append(mark)
    ET.ElementTree(mask).write(output / source.name, encoding="utf-8")
