#!/usr/bin/env python3
"""cfgshadow: find Python tool settings that are silently ignored.

Python dev tools (pytest, mypy, coverage, flake8, isort, ruff, black) each pick
ONE config file by their own precedence rules and never merge the others. A
[tool.flake8] table, a [tool:mypy] section, or settings in setup.cfg while an
empty pytest.ini exists all look fine and do nothing. cfgshadow replays each
tool's discovery for a project directory and reports which file wins and which
settings are dead.
"""
from __future__ import annotations

import argparse
import configparser
import json
import os
import sys

try:
    import tomllib
except ImportError:  # pragma: no cover
    tomllib = None

__version__ = "0.1.0"


def _read_ini(path):
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    try:
        cp.read(path, encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError) as exc:
        return None, str(exc)
    return cp, None


def _read_toml(path):
    if tomllib is None:
        return None, "tomllib unavailable (Python < 3.11)"
    try:
        with open(path, "rb") as fh:
            return tomllib.load(fh), None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        return None, str(exc)


class Project:
    def __init__(self, root):
        self.root = root
        self.ini = {}
        self.toml = {}
        self.errors = []
        for name in ("pytest.ini", ".pytest.ini", "tox.ini", "setup.cfg", "mypy.ini",
                     ".mypy.ini", ".coveragerc", ".flake8", ".isort.cfg", ".editorconfig"):
            p = os.path.join(root, name)
            if os.path.isfile(p):
                cp, err = _read_ini(p)
                if err:
                    self.errors.append((name, err))
                else:
                    self.ini[name] = cp
        for name in ("pyproject.toml", "ruff.toml", ".ruff.toml"):
            p = os.path.join(root, name)
            if os.path.isfile(p):
                data, err = _read_toml(p)
                if err:
                    self.errors.append((name, err))
                else:
                    self.toml[name] = data

    def has(self, name):
        return name in self.ini or name in self.toml

    def sections(self, name):
        cp = self.ini.get(name)
        return cp.sections() if cp else []

    def tool(self, key):
        data = self.toml.get("pyproject.toml") or {}
        t = data.get("tool", {})
        return t.get(key) if isinstance(t, dict) else None


def _nkeys(cp, section):
    try:
        return len(cp.options(section))
    except configparser.Error:
        return 0


def _count(obj):
    if isinstance(obj, dict):
        return sum(_count(v) if isinstance(v, dict) else 1 for v in obj.values())
    return 0


# Each candidate: (label, present(project) -> number of settings or None)

def _ini_sec(fname, section):
    def f(p):
        cp = p.ini.get(fname)
        if cp is None or not cp.has_section(section):
            return None
        return _nkeys(cp, section)
    return f


def _ini_prefix(fname, prefix):
    def f(p):
        cp = p.ini.get(fname)
        if cp is None:
            return None
        secs = [s for s in cp.sections() if s == prefix.rstrip(":") or s.startswith(prefix)]
        return sum(_nkeys(cp, s) for s in secs) if secs else None
    return f


def _toml_tool(key, sub=None):
    def f(p):
        t = p.tool(key)
        if not isinstance(t, dict):
            return None
        if sub is not None:
            t = t.get(sub)
            if not isinstance(t, dict):
                return None
        return _count(t)
    return f


def _file_exists(fname, counter=None):
    def f(p):
        if not p.has(fname):
            return None
        if counter:
            return counter(p)
        cp = p.ini.get(fname)
        if cp is not None:
            return sum(_nkeys(cp, s) for s in cp.sections())
        return _count(p.toml.get(fname) or {})
    return f


def _pytest_toml(p):
    t = p.tool("pytest")
    if not isinstance(t, dict):
        return None
    io = t.get("ini_options")
    native = {k: v for k, v in t.items() if k != "ini_options"}
    n = (_count(io) if isinstance(io, dict) else 0) + _count(native)
    return n


def _pytest_ini(fname):
    def f(p):
        cp = p.ini.get(fname)
        if cp is None:
            return None
        # pytest.ini / .pytest.ini win even when they have no [pytest] section
        return _nkeys(cp, "pytest") if cp.has_section("pytest") else 0
    return f


TOOLS = {
    "pytest": {
        "doc": "first match wins: pytest.ini, .pytest.ini, pyproject.toml, tox.ini, setup.cfg",
        "order": [
            ("pytest.ini", _pytest_ini("pytest.ini")),
            (".pytest.ini", _pytest_ini(".pytest.ini")),
            ("pyproject.toml [tool.pytest]", _pytest_toml),
            ("tox.ini [pytest]", _ini_sec("tox.ini", "pytest")),
            ("setup.cfg [tool:pytest]", _ini_sec("setup.cfg", "tool:pytest")),
        ],
        "never": [
            ("setup.cfg [pytest]", _ini_sec("setup.cfg", "pytest"),
             "pytest reads [tool:pytest] in setup.cfg, not [pytest]"),
            ("tox.ini [tool:pytest]", _ini_sec("tox.ini", "tool:pytest"),
             "pytest reads [pytest] in tox.ini, not [tool:pytest]"),
        ],
    },
    "mypy": {
        "doc": "first match wins: mypy.ini, .mypy.ini, pyproject.toml, setup.cfg",
        "order": [
            ("mypy.ini", _file_exists("mypy.ini")),
            (".mypy.ini", _file_exists(".mypy.ini")),
            ("pyproject.toml [tool.mypy]", _toml_tool("mypy")),
            ("setup.cfg [mypy]", _ini_prefix("setup.cfg", "mypy-")),
        ],
        "never": [
            ("setup.cfg [tool:mypy]", _ini_sec("setup.cfg", "tool:mypy"),
             "mypy reads [mypy] in setup.cfg, not [tool:mypy]"),
            ("tox.ini [mypy]", _ini_sec("tox.ini", "mypy"), "mypy never reads tox.ini"),
        ],
    },
    "coverage": {
        "doc": "first match wins: .coveragerc, setup.cfg [coverage:*], tox.ini [coverage:*], pyproject.toml [tool.coverage]",
        "order": [
            (".coveragerc", _file_exists(".coveragerc")),
            ("setup.cfg [coverage:*]", _ini_prefix("setup.cfg", "coverage:")),
            ("tox.ini [coverage:*]", _ini_prefix("tox.ini", "coverage:")),
            ("pyproject.toml [tool.coverage]", _toml_tool("coverage")),
        ],
        "never": [],
    },
    "flake8": {
        "doc": "first match wins: setup.cfg, tox.ini, .flake8 ([flake8] section); pyproject.toml is never read",
        "order": [
            ("setup.cfg [flake8]", _ini_sec("setup.cfg", "flake8")),
            ("tox.ini [flake8]", _ini_sec("tox.ini", "flake8")),
            (".flake8 [flake8]", _ini_sec(".flake8", "flake8")),
        ],
        "never": [
            ("pyproject.toml [tool.flake8]", _toml_tool("flake8"),
             "flake8 does not read pyproject.toml (only via the Flake8-pyproject plugin)"),
        ],
    },
    "isort": {
        "doc": "first match wins: .isort.cfg, pyproject.toml, setup.cfg, tox.ini, .editorconfig",
        "order": [
            (".isort.cfg", _file_exists(".isort.cfg")),
            ("pyproject.toml [tool.isort]", _toml_tool("isort")),
            ("setup.cfg [isort]", lambda p: _sum(_ini_sec("setup.cfg", "isort")(p), _ini_sec("setup.cfg", "tool:isort")(p))),
            ("tox.ini [isort]", lambda p: _sum(_ini_sec("tox.ini", "isort")(p), _ini_sec("tox.ini", "tool:isort")(p))),
            (".editorconfig isort keys", lambda p: _editorconfig_isort(p)),
        ],
        "never": [],
    },
    "ruff": {
        "doc": "first match wins: .ruff.toml, ruff.toml, pyproject.toml [tool.ruff]; no merging",
        "order": [
            (".ruff.toml", _file_exists(".ruff.toml")),
            ("ruff.toml", _file_exists("ruff.toml")),
            ("pyproject.toml [tool.ruff]", _toml_tool("ruff")),
        ],
        "never": [
            ("setup.cfg [ruff]", _ini_sec("setup.cfg", "ruff"), "ruff never reads setup.cfg"),
            ("tox.ini [ruff]", _ini_sec("tox.ini", "ruff"), "ruff never reads tox.ini"),
        ],
    },
    "black": {
        "doc": "pyproject.toml [tool.black] only",
        "order": [("pyproject.toml [tool.black]", _toml_tool("black"))],
        "never": [
            ("setup.cfg [black]", _ini_sec("setup.cfg", "black"), "black only reads pyproject.toml"),
            ("setup.cfg [tool:black]", _ini_sec("setup.cfg", "tool:black"), "black only reads pyproject.toml"),
            ("tox.ini [black]", _ini_sec("tox.ini", "black"), "black only reads pyproject.toml"),
            (".flake8 [black]", _ini_sec(".flake8", "black"), "black only reads pyproject.toml"),
        ],
    },
}


def _sum(*vals):
    present = [v for v in vals if v is not None]
    return sum(present) if present else None


def _editorconfig_isort(p):
    cp = p.ini.get(".editorconfig")
    if cp is None:
        return None
    n = 0
    for s in cp.sections():
        for k in cp.options(s):
            if k in ("known_first_party", "known_third_party", "profile", "line_length",
                     "multi_line_output", "force_single_line", "skip"):
                n += 1
    return n or None


def _mypy_setup(p):
    cp = p.ini.get("setup.cfg")
    if cp is None:
        return None
    secs = [s for s in cp.sections() if s == "mypy" or s.startswith("mypy-")]
    return sum(_nkeys(cp, s) for s in secs) if secs else None


TOOLS["mypy"]["order"][3] = ("setup.cfg [mypy]", _mypy_setup)


def analyze(root, tools=None):
    p = Project(root)
    report = {"root": root, "tools": {}, "findings": [], "errors": [
        {"file": f, "error": e} for f, e in p.errors]}
    for name, spec in TOOLS.items():
        if tools and name not in tools:
            continue
        present = [(label, fn(p)) for label, fn in spec["order"]]
        present = [(l, n) for l, n in present if n is not None]
        winner = present[0] if present else None
        report["tools"][name] = {
            "rule": spec["doc"],
            "winner": winner[0] if winner else None,
            "winner_settings": winner[1] if winner else 0,
        }
        if winner:
            for label, n in present[1:]:
                if n == 0:
                    continue
                sev = "high" if winner[1] == 0 else "medium"
                why = ("%s wins but is empty, so these %d setting(s) are dead" % (winner[0], n)
                       if winner[1] == 0 else
                       "%s wins; tools never merge config files" % winner[0])
                report["findings"].append({"kind": "shadowed", "tool": name, "severity": sev,
                                           "where": label, "settings": n, "why": why})
            if winner[1] == 0 and len(present) == 1:
                report["findings"].append({"kind": "empty-winner", "tool": name, "severity": "low",
                                           "where": winner[0], "settings": 0,
                                           "why": "config file is selected but sets nothing"})
        for label, fn, why in spec["never"]:
            n = fn(p)
            if n is not None:
                report["findings"].append({"kind": "never-read", "tool": name, "severity": "high",
                                           "where": label, "settings": n, "why": why})
    order = {"high": 0, "medium": 1, "low": 2}
    report["findings"].sort(key=lambda f: (order[f["severity"]], f["tool"], f["where"]))
    return report


def render(report):
    out = ["cfgshadow %s  root=%s" % (__version__, report["root"]), ""]
    for e in report["errors"]:
        out.append("PARSE-ERROR %s: %s" % (e["file"], e["error"]))
    out.append("effective config per tool:")
    for name, t in report["tools"].items():
        if t["winner"]:
            out.append("  %-9s <- %s (%d settings)" % (name, t["winner"], t["winner_settings"]))
    out.append("")
    if not report["findings"]:
        out.append("no dead settings found")
    for f in report["findings"]:
        out.append("[%s] %s %s: %s (%d settings) - %s" % (
            f["severity"].upper(), f["kind"], f["tool"], f["where"], f["settings"], f["why"]))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="cfgshadow", description=__doc__.splitlines()[0])
    ap.add_argument("root", nargs="?", default=".", help="project directory (default .)")
    ap.add_argument("--tool", action="append", choices=sorted(TOOLS), help="limit to tool(s)")
    ap.add_argument("--json", action="store_true", help="emit JSON")
    ap.add_argument("--fail-on", choices=["high", "medium", "low", "never"], default="medium",
                    help="exit 1 if a finding at or above this severity exists (default medium)")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    if not os.path.isdir(a.root):
        print("cfgshadow: not a directory: %s" % a.root, file=sys.stderr)
        return 2
    rep = analyze(a.root, a.tool)
    print(json.dumps(rep, indent=2) if a.json else render(rep))
    if a.fail_on == "never":
        return 0
    rank = {"high": 0, "medium": 1, "low": 2}
    return 1 if any(rank[f["severity"]] <= rank[a.fail_on] for f in rep["findings"]) else 0


if __name__ == "__main__":
    sys.exit(main())
