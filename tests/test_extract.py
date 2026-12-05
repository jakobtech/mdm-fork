"""Archive part detection and extractor command lines.

Run: python tests/test_extract.py
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vireo import extract  # noqa: E402


def _touch(folder: str, *names: str) -> None:
    for name in names:
        with open(os.path.join(folder, name), "wb") as handle:
            handle.write(b"x")


def test_finds_multipart_rar():
    with tempfile.TemporaryDirectory() as tmp:
        _touch(tmp, "MyGame.part01.rar", "MyGame.part02.rar", "MyGame.part10.rar",
               "notes.txt")
        found = extract.find_volumes(tmp)
        assert len(found) == 1, found
        archive = found[0]
        assert archive.name == "MyGame", archive.name
        assert archive.parts == 3, archive.parts
        assert archive.first.endswith("MyGame.part01.rar"), archive.first
        assert [os.path.basename(v) for v in archive.volumes] == [
            "MyGame.part01.rar", "MyGame.part02.rar", "MyGame.part10.rar"]
        assert archive.size == 3


def test_finds_old_volume_set():
    with tempfile.TemporaryDirectory() as tmp:
        _touch(tmp, "Old.rar", "Old.r00", "Old.r01")
        found = extract.find_volumes(tmp)
        assert len(found) == 1, found
        assert found[0].name == "Old"
        assert found[0].parts == 3
        assert os.path.basename(found[0].first) == "Old.rar"


def test_finds_split_volumes():
    with tempfile.TemporaryDirectory() as tmp:
        _touch(tmp, "Split.001", "Split.002")
        found = extract.find_volumes(tmp)
        assert len(found) == 1, found
        assert found[0].name == "Split" and found[0].parts == 2


def test_single_archive():
    with tempfile.TemporaryDirectory() as tmp:
        _touch(tmp, "Solo.rar")
        found = extract.find_volumes(tmp)
        assert len(found) == 1 and found[0].parts == 1


def test_empty_folder():
    with tempfile.TemporaryDirectory() as tmp:
        assert extract.find_volumes(tmp) == []
        assert extract.find_volumes(os.path.join(tmp, "missing")) == []


def test_commands():
    rar = extract.Tool("WinRAR", r"C:\Program Files\WinRAR\Rar.exe", "rar")
    assert extract.command(rar, "a.part01.rar", "out") == [
        rar.path, "x", "-y", "-o+", "a.part01.rar", "out" + os.sep]
    seven = extract.Tool("7-Zip", "/usr/bin/7z", "7z")
    assert extract.command(seven, "a.rar", "out") == [
        "/usr/bin/7z", "x", "-y", "-oout", "a.rar"]
    unar = extract.Tool("unar", "/usr/bin/unar", "unar")
    assert extract.command(unar, "a.rar", "out") == [
        "/usr/bin/unar", "-o", "out", "-f", "a.rar"]


def test_extract_runs_the_tool():
    """The subprocess plumbing works (a fake extractor stands in for WinRAR)."""
    if os.name != "posix":
        return
    with tempfile.TemporaryDirectory() as tmp:
        first = os.path.join(tmp, "Demo.part01.rar")
        with open(first, "wb") as handle:
            handle.write(b"x")
        tool_path = os.path.join(tmp, "fake-rar")
        with open(tool_path, "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\nmkdir -p "$5"\nprintf unpacked > "$5/out.bin"\n')
        os.chmod(tool_path, 0o755)
        tool = extract.Tool("Fake", tool_path, "rar")
        lines: list[str] = []
        target = os.path.join(tmp, "out")
        code = extract.extract(first, target, tool, lines.append)
        assert code == 0, (code, lines)
        with open(os.path.join(target, "out.bin"), "rb") as handle:
            assert handle.read() == b"unpacked"


def test_target_and_hint():
    assert extract.target_for("/games/MyGame") == os.path.join("/games/MyGame", "extracted")
    assert extract.tool_hint()


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    failed = 0
    for test in tests:
        try:
            test()
            print(f"  OK  {test.__name__}")
        except Exception as e:
            failed += 1
            print(f" FAIL {test.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} tests passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
