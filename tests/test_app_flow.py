"""App tests: dialog -> batch -> download -> pause/resume -> persistence.

Runs without a screen (Qt offscreen) against a local HTTP server.
Run: python tests/test_app_flow.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("VIREO_HOME", tempfile.mkdtemp(prefix="vireo-flow-home-"))

from PyQt6.QtCore import QTime  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from vireo import batch  # noqa: E402
from vireo.engine import DownloadManager  # noqa: E402
from vireo.store import Settings, load_queue, save_queue  # noqa: E402
from vireo.ui.add_dialog import AddLinksDialog  # noqa: E402
from vireo.ui.mainwindow import MainWindow  # noqa: E402
from vireo.ui.settings_dialog import SettingsDialog  # noqa: E402
from vireo.ui.theme import MONO, STYLESHEET  # noqa: E402

FILES = {
    "/dl/Alpha.part01.rar": os.urandom(2 * 1024 * 1024),
    "/dl/Alpha.part02.rar": os.urandom(1536 * 1024),
    "/dl/Alpha.part03.rar": os.urandom(1024 * 1024),
}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        payload = FILES.get(self.path)
        if payload is None:
            body = b"missing"
            self.send_response(404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        rng = self.headers.get("Range")
        start, end = 0, len(payload) - 1
        if rng:
            first, _, last = rng.split("=", 1)[1].partition("-")
            start = int(first or 0)
            end = int(last) if last else end
            end = min(end, len(payload) - 1)
        body = payload[start:end + 1]
        self.send_response(206 if rng else 200)
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):
        pass


def _wait(app, predicate, timeout=60.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return False


def _fresh_home() -> str:
    home = tempfile.mkdtemp(prefix="vireo-flow-home-")
    os.environ["VIREO_HOME"] = home
    return home


def test_dialog_batch_download_and_filters(app, base):
    home = _fresh_home()
    target = os.path.join(home, "Downloads")
    settings = Settings(download_dir=target, connections=2, max_parallel=2,
                        require_adapter=False)
    window = MainWindow(settings)
    window.show()
    try:
        text = "\n".join(base + path for path in FILES)
        dialog = AddLinksDialog(settings, window)
        dialog.links.setPlainText(text)
        app.processEvents()
        assert dialog.folder_edit.text() == "Alpha", dialog.folder_edit.text()
        assert "Alpha" in dialog.preview.text()
        assert dialog.ok_btn.isEnabled()
        assert dialog.accept() is None and dialog.result() == 1  # QDialog.Accepted

        urls, base_dir, folder, skip = dialog.values()
        window.engine.add_batch(urls, base_dir, folder, skip)
        app.processEvents()
        group = window.tree.topLevelItem(0)
        assert window.tree.topLevelItemCount() == 1, window.tree.topLevelItemCount()
        assert group.childCount() == 3, group.childCount()
        assert group.text(0) == "Alpha"
        assert group.isExpanded() is False, "the parts start collapsed"
        assert window.groups.count() == 1
        assert "Alpha  (3)" in window.groups.item(0).text()

        window.engine.start_all()
        assert _wait(app, lambda: all(
            window.engine.jobs[i].status in ("done", "error") for i in window.engine.order)), \
            [window.engine.jobs[i].status for i in window.engine.order]

        for name, payload in FILES.items():
            path = os.path.join(target, "Alpha", os.path.basename(name))
            assert os.path.isfile(path), path
            with open(path, "rb") as handle:
                assert handle.read() == payload, f"content of {name} differs"

        group = window.tree.topLevelItem(0)
        rows = {group.child(r).text(0): group.child(r).text(5) for r in range(3)}
        assert all(status == "Done" for status in rows.values()), rows
        assert group.child(0).text(2).endswith("MB"), group.child(0).text(2)
        assert group.text(5) == "3 done", group.text(5)

        # Filters: "Completed" shows everything, "Active" hides the whole game.
        window.filters.setCurrentRow(3)
        app.processEvents()
        assert all(not group.child(r).isHidden() for r in range(3))
        assert not group.isHidden()
        window.filters.setCurrentRow(1)
        app.processEvents()
        assert all(group.child(r).isHidden() for r in range(3))
        assert group.isHidden(), "a game without visible parts is hidden too"
        # Group filter
        window.groups.setCurrentRow(0)
        app.processEvents()
        assert all(not group.child(r).isHidden() for r in range(3))
    finally:
        window.close()
        app.processEvents()


def test_pause_resume_remove(app, base):
    home = _fresh_home()
    settings = Settings(download_dir=os.path.join(home, "Downloads"), max_parallel=1,
                        require_adapter=False)
    window = MainWindow(settings)
    window.show()
    try:
        urls = [base + "/dl/Alpha.part01.rar"]
        window.engine.add_batch(urls, settings.download_dir, "Pause", False)
        job_id = window.engine.order[0]
        window.tree.topLevelItem(0).child(0).setSelected(True)
        window._pause()
        app.processEvents()
        assert window.engine.jobs[job_id].status == "paused"
        window._start()
        assert _wait(app, lambda: window.engine.jobs[job_id].status == "done"), \
            window.engine.jobs[job_id].status
        assert window.tree.topLevelItem(0).child(0).text(5) == "Done"

        window.engine.remove(job_id)
        app.processEvents()
        assert window.tree.topLevelItemCount() == 0
        assert window.groups.count() == 0
    finally:
        window.close()
        app.processEvents()


def test_error_status(app, base):
    home = _fresh_home()
    settings = Settings(download_dir=os.path.join(home, "Downloads"), require_adapter=False)
    window = MainWindow(settings)
    try:
        window.engine.add_batch([base + "/dl/Missing.part01.rar"], settings.download_dir, "Errors", False)
        job_id = window.engine.order[0]
        window.engine.start_all()
        assert _wait(app, lambda: window.engine.jobs[job_id].status in ("error", "done")), \
            window.engine.jobs[job_id].status
        job = window.engine.jobs[job_id]
        assert job.status == "error", job.status
        assert job.error, "no error message"
        assert window.tree.topLevelItem(0).child(0).text(5) == "Error"
        assert job.error in window.tree.topLevelItem(0).child(0).toolTip(5)

        # The footer offers to fetch the failed file again.
        window._tick()
        app.processEvents()
        assert window.retry_button.isEnabled()
        assert "(1)" in window.retry_button.text(), window.retry_button.text()
    finally:
        window.close()
        app.processEvents()


def test_settings_and_queue_persistence(app, base):
    home = _fresh_home()
    settings = Settings(download_dir=os.path.join(home, "Downloads"))
    dialog = SettingsDialog(settings)
    dialog.connections.setValue(7)
    dialog.max_parallel.setValue(2)
    dialog.timeout.setValue(33)
    dialog.show_window.setChecked(True)
    dialog.retry_check.setChecked(True)
    dialog.shutdown_check.setChecked(True)
    dialog.theme.setCurrentIndex(dialog.theme.findData("mono"))
    dialog.speed_limit.setValue(2048)
    dialog.adaptive_check.setChecked(False)
    dialog.schedule_check.setChecked(True)
    dialog.schedule_from.setTime(QTime(2, 30))
    dialog.schedule_to.setTime(QTime(6, 15))
    dialog.notify_check.setChecked(False)
    dialog.tray_check.setChecked(True)
    dialog._save()
    reloaded = Settings.load()
    assert (reloaded.connections, reloaded.max_parallel, reloaded.solver_timeout) == (7, 2, 33)
    assert reloaded.show_solver_window is True
    assert reloaded.retry_on_error is True
    assert reloaded.shutdown_when_done is True
    assert reloaded.require_adapter is True, "the adapter lock must stay on by default"
    assert Settings().shutdown_when_done is False, "shutting the PC down is opt-in"
    assert reloaded.theme == "mono", reloaded.theme
    assert Settings().theme == "aurora", "the colour theme is the default"
    assert reloaded.speed_limit == 2048, reloaded.speed_limit
    assert reloaded.adaptive_connections is False
    assert reloaded.schedule_enabled is True
    assert (reloaded.schedule_from, reloaded.schedule_to) == ("02:30", "06:15")
    assert reloaded.notifications is False
    assert reloaded.close_to_tray is True
    assert Settings().speed_limit == 0, "no limit unless the user sets one"
    assert Settings().adaptive_connections is True

    manager = DownloadManager(reloaded)
    manager.add_batch([base + "/dl/Alpha.part01.rar", base + "/dl/Alpha.part02.rar"],
                      reloaded.download_dir, "Restored", False)
    save_queue(manager.snapshot())
    manager.shutdown()

    assert len(load_queue()) == 2
    window = MainWindow(Settings.load())
    try:
        assert window.tree.topLevelItemCount() == 1
        assert window.tree.topLevelItem(0).childCount() == 2
        assert window.tree.topLevelItem(0).text(0) == "Restored"
        assert window.engine.jobs[window.engine.order[0]].status == "queued"
    finally:
        window.close()
        app.processEvents()


def test_many_links_and_bad_names(app, base):
    home = _fresh_home()
    settings = Settings(download_dir=os.path.join(home, "Downloads"))
    window = MainWindow(settings)
    try:
        urls = [base + "/dl/Teil.part01.rar"] * 3
        urls += [base + "/dl/Big:Game?*.part01.rar", base + "/dl/Big:Game?*.part02.rar"]
        window.engine.add_batch(urls, settings.download_dir, "Many", False)
        app.processEvents()
        group = window.tree.topLevelItem(0)
        assert window.tree.topLevelItemCount() == 1
        names = [group.child(r).text(0) for r in range(group.childCount())]
        assert len(names) == 5, names
        assert len(set(names)) == 5, names
        assert all("?" not in n and ":" not in n and "*" not in n for n in names), names
        # Duplicates get a counter before the extension, parts stay readable.
        assert names[0] == "Teil.part01.rar" and names[1] == "Teil.part01 (2).rar", names[:2]
        assert names[2] == "Teil.part01 (3).rar", names[:3]
    finally:
        window.close()
        app.processEvents()


def test_folder_collision(app):
    home = _fresh_home()
    target = os.path.join(home, "Downloads")
    os.makedirs(os.path.join(target, "Spiel"))
    with open(os.path.join(target, "Spiel", "existing.bin"), "wb") as handle:
        handle.write(b"x")
    settings = Settings(download_dir=target)
    dialog = AddLinksDialog(settings)
    dialog.links.setPlainText("https://files.test/a#Spiel.part01.rar")
    app.processEvents()
    assert dialog.folder_edit.text() == "Spiel (2)", dialog.folder_edit.text()
    assert batch.group_name_for(["https://x/a#Spiel.part01.rar"]) == "Spiel"


def test_remove_whole_group_at_once(app, base):
    """One row per game: choosing it and removing clears every part at once."""
    home = _fresh_home()
    settings = Settings(download_dir=os.path.join(home, "Downloads"), require_adapter=False)
    window = MainWindow(settings)
    try:
        window.engine.add_batch(
            [base + "/dl/Alpha.part01.rar", base + "/dl/Alpha.part02.rar"],
            settings.download_dir, "Alpha", False)
        app.processEvents()
        group = window.tree.topLevelItem(0)
        assert group.childCount() == 2, group.childCount()
        assert group.isExpanded() is False, "parts start collapsed"

        # Opening a game is remembered when the tree is rebuilt.
        group.setExpanded(True)
        window._rebuild_table()
        app.processEvents()
        group = window.tree.topLevelItem(0)
        assert group.isExpanded() is True

        # The selection of a game stands for all of its parts.
        group.setSelected(True)
        ids = window._selected_ids()
        assert len(ids) == 2, ids

        signals = []
        window.engine.jobs_removed.connect(signals.append)
        window.engine.remove_many(ids)
        app.processEvents()
        assert window.tree.topLevelItemCount() == 0
        assert window.groups.count() == 0
        assert len(signals) == 1, signals
    finally:
        window.close()
        app.processEvents()


def test_sparkline_and_keyboard_toggle(app, base):
    home = _fresh_home()
    settings = Settings(download_dir=os.path.join(home, "Downloads"), max_parallel=1,
                        require_adapter=False)
    window = MainWindow(settings)
    window.show()
    try:
        window.spark.push(1200)
        window.spark.push(3400)
        assert window.spark._samples[-2:] == [1200.0, 3400.0], window.spark._samples

        window.engine.add_batch([base + "/dl/Alpha.part01.rar"],
                                settings.download_dir, "Keys", False)
        app.processEvents()
        job = window.engine.jobs[window.engine.order[0]]
        job.status = "paused"
        child = window.tree.topLevelItem(0).child(0)
        child.setSelected(True)
        window._toggle_selected()
        assert _wait(app, lambda: job.status == "done"), (job.status, job.error)

        # Space on a running selection pauses instead of resuming.
        job.status = "downloading"
        job.stop.clear()
        window._toggle_selected()
        assert job.status == "paused", job.status
        keys = {sc.key().toString() for sc in window._shortcuts}
        assert "Space" in keys and "Ctrl+O" in keys, keys
    finally:
        window.close()
        app.processEvents()


def test_mono_keeps_semantic_colours(app):
    """Black and white chrome, but downloading/done/error stay coloured."""
    def channels(colour: str) -> tuple[int, int, int]:
        value = colour.lstrip("#")
        return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)

    red, green, blue = channels(MONO.status["error"])
    assert red > blue + 40, "errors must stay clearly red in Mono"
    green_r, green_g, green_b = channels(MONO.status["done"])
    assert green_g > green_r + 40, "finished downloads stay green"
    down_r, down_g, down_b = channels(MONO.status["downloading"])
    assert down_b > down_r + 40, "running downloads stay blue"
    assert MONO.progress["error"] == MONO.status["error"]


def test_adapter_change_pauses_downloads(app, base):
    """Changing the adapter stops running jobs before the binding flips."""
    home = _fresh_home()
    settings = Settings(download_dir=os.path.join(home, "Downloads"))
    window = MainWindow(settings)
    try:
        window.engine.add_batch([base + "/dl/Alpha.part01.rar"],
                                settings.download_dir, "Bind", False)
        job = window.engine.jobs[window.engine.order[0]]
        window.engine.pause(job.id)
        job.status = "downloading"  # pretend it is running
        window._pause_for_binding("", "tun0")
        assert job.status == "paused", job.status

        # The same adapter changes nothing.
        job.status = "downloading"
        window._pause_for_binding("tun0", "tun0")
        assert job.status == "downloading", job.status
        job.status = "paused"
    finally:
        window.close()
        app.processEvents()


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    app = QApplication(sys.argv)
    app.setStyleSheet(STYLESHEET)

    tests = [
        ("Dialog -> Batch -> Download -> Filter", lambda: test_dialog_batch_download_and_filters(app, base)),
        ("Pause/Resume/Remove", lambda: test_pause_resume_remove(app, base)),
        ("Error status", lambda: test_error_status(app, base)),
        ("Settings + queue", lambda: test_settings_and_queue_persistence(app, base)),
        ("Many links + filenames", lambda: test_many_links_and_bad_names(app, base)),
        ("Remove a whole game at once", lambda: test_remove_whole_group_at_once(app, base)),
        ("Sparkline + keyboard toggle", lambda: test_sparkline_and_keyboard_toggle(app, base)),
        ("Mono keeps semantic colours", lambda: test_mono_keeps_semantic_colours(app)),
        ("Adapter change pauses downloads", lambda: test_adapter_change_pauses_downloads(app, base)),
        ("Folder collision", lambda: test_folder_collision(app)),
    ]
    failed = 0
    for name, test in tests:
        try:
            test()
            print(f"  OK   {name}")
        except Exception as e:
            failed += 1
            print(f"  FAIL {name}: {type(e).__name__}: {e}")
    server.shutdown()
    print(f"\n{len(tests) - failed}/{len(tests)} app tests passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
