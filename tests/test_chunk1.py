import json
import xml.etree.ElementTree as ET

import numpy as np

from streampulse.emitters import FileSink, to_json, to_xml
from streampulse.metrics import FrameAnalyzer
from streampulse.sources import FileSource, StreamError, SyntheticSource
from streampulse.worker import IngestWorker


def collector():
    out = []
    return out, lambda kind, data: out.append((kind, data))


def test_metrics_detect_black_silence_and_scene_change():
    src, a = SyntheticSource(scene_every=10), FrameAnalyzer()
    ms = [a.analyze(*src.read()) for _ in range(49)]   # ms[k] is frame k+1
    assert any(m["scene_change"] for m in ms[8:11])     # cut at frame 10
    assert all(m["silent"] for m in ms[19:29])           # scene 2 silent
    assert all(m["black"] for m in ms[39:49])            # scene 4 black slate
    assert not ms[5]["black"] and not ms[5]["silent"] and ms[5]["motion"] > 0


def test_event_schema_and_serialization():
    out, sink = collector()
    w = IngestWorker(SyntheticSource(), [sink], heartbeat_every=5)
    for _ in range(10):
        w.step()
    events = [d for k, d in out if k == "event"]
    assert len(events) == 10 and sum(k == "heartbeat" for k, _ in out) == 2
    e = events[-1]
    for key in ("seq", "ts", "stream_id", "brightness", "motion", "scene_score", "scene_change",
                "audio_rms_db", "black", "silent", "status"):
        assert key in e
    assert json.loads(to_json(e)) == e
    root = ET.fromstring(to_xml(events))
    assert len(root) == 10 and root[0].find("seq").text == "1"


def test_fault_tolerance_with_corrupt_chunks():
    w = IngestWorker(SyntheticSource(fail_rate=0.3, seed=1))
    h = w.run(max_frames=200)
    assert w.seq == 200 and h["errors"] > 0 and h["frames_ok"] > 0
    assert h["frames_ok"] + h["errors"] == 200 and 0 < h["availability"] < 1


def test_consecutive_errors_mark_down_and_reconnect():
    class Dead:
        reopened = 0
        def read(self): raise StreamError("no signal")
        def reopen(self): Dead.reopened += 1
    w = IngestWorker(Dead(), max_consecutive_errors=3)
    for _ in range(3):
        assert w.step() is None
    assert w.status == "DOWN" and w.reconnects == 1 and Dead.reopened == 1


def test_bad_frame_and_broken_sink_do_not_crash():
    class Bad:
        def read(self): return np.zeros((0,), np.uint8), None
        def reopen(self): pass
    def boom(kind, data): raise RuntimeError("disk full")
    w = IngestWorker(Bad(), [boom])
    w.run(max_frames=5)
    assert w.errors == 5
    assert IngestWorker(SyntheticSource(), [boom]).step() is not None


def test_missing_file_source_is_handled():
    w = IngestWorker(FileSource("does_not_exist.mp4"), max_consecutive_errors=2)
    w.run(max_frames=4)
    assert w.errors == 4 and w.reconnects == 2


def test_file_sink_writes_outputs(tmp_path):
    w = IngestWorker(SyntheticSource(), [FileSink(tmp_path, xml_window=5)], heartbeat_every=4)
    w.run(max_frames=8)
    assert len((tmp_path / "feed.jsonl").read_text().splitlines()) == 8
    assert len(ET.parse(tmp_path / "feed.xml").getroot()) == 5
    assert json.loads((tmp_path / "health.json").read_text())["frames_ok"] == 8
