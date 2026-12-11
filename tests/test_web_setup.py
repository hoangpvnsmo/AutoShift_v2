"""Node discovery must tolerate an editor opened before the Windows installer."""

from pathlib import Path
import os
import sys

import pytest

import setup_web


@pytest.fixture
def missing_node(monkeypatch):
    monkeypatch.setattr(setup_web.shutil, "which", lambda name: None)
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        monkeypatch.delenv(variable, raising=False)


def test_node_on_path_has_priority(tmp_path, monkeypatch):
    monkeypatch.setattr(setup_web.shutil, "which", lambda name: "installed/node.exe")
    assert setup_web.find_node(tmp_path) == "installed/node.exe"


def test_existing_portable_node_is_supported(tmp_path, missing_node):
    node = tmp_path / ".tools/node-v22.24.0-win-x64/node.exe"
    node.parent.mkdir(parents=True)
    node.touch()
    assert Path(setup_web.find_node(tmp_path)) == node


@pytest.mark.parametrize("variable,relative", [
    ("ProgramFiles", "nodejs/node.exe"),
    ("ProgramFiles(x86)", "nodejs/node.exe"),
    ("LOCALAPPDATA", "Programs/nodejs/node.exe"),
])
def test_installed_node_found_without_updated_path(tmp_path, monkeypatch, missing_node, variable, relative):
    folder = tmp_path / "installed"
    node = folder / relative
    node.parent.mkdir(parents=True)
    node.touch()
    monkeypatch.setenv(variable, str(folder))
    assert Path(setup_web.find_node(tmp_path)) == node


def test_missing_node_returns_none(tmp_path, missing_node):
    assert setup_web.find_node(tmp_path) is None


def test_build_uses_detected_node_and_supplies_its_path(tmp_path, monkeypatch, missing_node):
    monkeypatch.setattr(setup_web, "__file__", str(tmp_path / "setup_web.py"))
    node = tmp_path / "Program Files/nodejs/node.exe"
    npm = node.parent / "node_modules/npm/bin/npm-cli.js"
    npm.parent.mkdir(parents=True)
    node.touch()
    npm.touch()
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "Program Files"))
    monkeypatch.setattr(sys, "argv", ["setup_web.py", "--build-only"])
    calls = []
    monkeypatch.setattr(setup_web.subprocess, "run", lambda command, **options: calls.append((command, options)))
    setup_web.main()
    assert [command[2:] for command, _ in calls] == [["ci"], ["run", "build"]]
    for command, options in calls:
        assert Path(command[0]) == node
        assert Path(command[1]) == npm
        assert options["env"]["PATH"].split(os.pathsep)[0] == str(node.parent)
        assert options["check"]
