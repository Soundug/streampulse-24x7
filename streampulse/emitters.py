"""Structured metadata output: JSON Lines + rolling XML snapshot + health JSON."""
import json
import os
import xml.etree.ElementTree as ET
from collections import deque


def to_json(record):
    return json.dumps(record, separators=(",", ":"))


def _text(v):
    if v is None:
        return ""
    return str(v).lower() if isinstance(v, bool) else str(v)


def to_xml(records, root_tag="feed", item_tag="event"):
    root = ET.Element(root_tag)
    for r in records:
        el = ET.SubElement(root, item_tag)
        for k, v in r.items():
            ET.SubElement(el, k).text = _text(v)
    return ET.tostring(root, encoding="unicode")


def _atomic_write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)  # readers never see a half-written file


class FileSink:
    """Appends events to feed.jsonl, keeps feed.xml as the last N events, health.json as latest heartbeat."""

    def __init__(self, out_dir, xml_window=50):
        out_dir = str(out_dir)
        os.makedirs(out_dir, exist_ok=True)
        self.jsonl = os.path.join(out_dir, "feed.jsonl")
        self.xml = os.path.join(out_dir, "feed.xml")
        self.health = os.path.join(out_dir, "health.json")
        self.window = deque(maxlen=xml_window)

    def __call__(self, kind, data):
        if kind == "event":
            with open(self.jsonl, "a", encoding="utf-8") as f:
                f.write(to_json(data) + "\n")
            self.window.append(data)
            _atomic_write(self.xml, to_xml(self.window))
        elif kind == "heartbeat":
            _atomic_write(self.health, to_json(data))
