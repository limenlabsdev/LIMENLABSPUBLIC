"""Report the saved values and ranges of top-level Grasshopper number sliders."""

import argparse
import json
import sys

from .canvas import canvas, item
from .manifest import GhxError, read_definition
from .safetext import sanitize

# Grasshopper's built-in Number Slider type (GH_NumberSlider).
SLIDER_TYPE = "57da07bd-ecab-415d-9d86-af36d7073abc"


def _slider_values(container):
    values = {}
    for slider in container.findall("chunks/chunk[@name='Slider']"):
        for entry in slider.findall("items/item"):
            name = entry.get("name")
            if name:
                values[name] = entry.text
    return values


def read_sliders(path):
    _, definition = read_definition(path)
    rows = []
    for obj, container in canvas(definition):
        type_id = item(obj, "GUID").strip().lower()
        if type_id != SLIDER_TYPE:
            continue
        values = _slider_values(container)
        rows.append({
            "id": item(container, "InstanceGuid"),
            "nickname": item(container, "NickName"),
            "value": values.get("Value"),
            "min": values.get("Min"),
            "max": values.get("Max"),
        })
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("definition")
    parser.add_argument("--json", action="store_true", help="emit an array of sliders")
    args = parser.parse_args(argv)
    try:
        sliders = read_sliders(args.definition)
    except (GhxError, OSError) as exc:
        print(f"ghx-sliders: {sanitize(exc)}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(sliders, indent=2))
    elif not sliders:
        print("No number sliders on the top-level canvas.")
    else:
        for slider in sliders:
            name = slider["nickname"] or "Number Slider"
            value, low, high = (slider[key] or "?" for key in ("value", "min", "max"))
            print(f"{sanitize(name)} [{sanitize(slider['id'])}] = {sanitize(value)} (range {sanitize(low)} to {sanitize(high)})")
    return 0
