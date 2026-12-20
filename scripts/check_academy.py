#!/usr/bin/env python3
"""Check that the offline Academy catalog covers the app navigation."""

from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys


class AppMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.panels = set()
        self.destinations = set()
        self.scripts = set()
        self.styles = set()

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        identifier = attributes.get("id")
        classes = attributes.get("class", "").split()
        if identifier:
            self.ids.add(identifier)
            if "panel" in classes:
                self.panels.add(identifier)
        if "sidebar-nav-item" in classes and attributes.get("data-panel"):
            self.destinations.add(attributes["data-panel"])
        if tag == "script" and attributes.get("src"):
            self.scripts.add(attributes["src"])
        if tag == "link" and attributes.get("rel") == "stylesheet" and attributes.get("href"):
            self.styles.add(attributes["href"])


def validate(root: Path) -> int:
    frontend = root / "frontend"
    markup = AppMarkup()
    markup.feed((frontend / "index.html").read_text(encoding="utf-8"))
    catalog = json.loads((frontend / "academy" / "guides.json").read_text(encoding="utf-8"))
    if set(catalog) != {"topics", "guides"} or not catalog["guides"] or not catalog["topics"]:
        raise ValueError("Academy requires topics and guides. Release identity is supplied by the app.")
    if "/static/js/academy.js" not in markup.scripts or "academy-panel" not in markup.destinations:
        raise ValueError("Academy is missing from the app navigation or script list.")
    assets = (frontend / "js" / "academy.js", frontend / "css" / "academy.css",
              frontend / "img" / "icons" / "academy.svg")
    if "/static/css/academy.css" not in markup.styles or not all(asset.is_file() for asset in assets):
        raise ValueError("Academy script, style or icon are missing from the frontend bundle.")

    routing = (frontend / "js" / "app.js").read_text(encoding="utf-8")
    aliases = dict(re.findall(r"panelId === '([\w-]+)' \? '([\w-]+)' : panelId", routing))
    topics = catalog["topics"]
    if not isinstance(topics, dict) or not all(isinstance(value, str) and value.strip() for value in topics.values()):
        raise ValueError("Each topic needs a name.")
    requested = markup.destinations - {"academy-panel"}
    uncovered = requested.copy()
    guide_ids = set()
    required = {"id", "topic", "title", "panel", "summary", "steps"}
    optional = {"control", "requirement", "terms"}
    for guide in catalog["guides"]:
        identity = guide.get("id") or "<missing>"
        if not required <= guide.keys() or guide.keys() - (required | optional):
            raise ValueError(f"{identity}: use the Academy guide fields.")
        if identity in guide_ids or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", identity):
            raise ValueError(f"{identity}: guide ID must be unique and URL-safe.")
        guide_ids.add(identity)
        if guide["topic"] not in topics:
            raise ValueError(f"{identity}: unknown topic.")
        for field in guide.keys() - {"steps"}:
            if not isinstance(guide[field], str) or not guide[field].strip():
                raise ValueError(f"{identity}: {field} must have text.")
        steps = guide["steps"]
        if not isinstance(steps, list) or not 2 <= len(steps) <= 6 or not all(
            isinstance(step, str) and step.strip() for step in steps
        ):
            raise ValueError(f"{identity}: provide two to six usable steps.")
        destination = guide["panel"]
        if destination not in requested or aliases.get(destination, destination) not in markup.panels:
            raise ValueError(f"{identity}: missing navigation destination {destination}.")
        uncovered.discard(destination)
        if guide.get("control") and guide["control"] not in markup.ids:
            raise ValueError(f"{identity}: missing control {guide['control']}.")
    if uncovered:
        raise ValueError("Academy guides are missing for " + ", ".join(sorted(uncovered)))
    return len(guide_ids)


if __name__ == "__main__":
    try:
        count = validate(Path(__file__).resolve().parents[1])
    except (OSError, ValueError, TypeError) as error:
        print(f"Academy verification failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    print(f"Academy verified: {count} guides covering all application navigation destinations.")
