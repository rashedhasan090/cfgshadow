import os, sys, tempfile, unittest, json, io, contextlib
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import cfgshadow as cs


def mk(files):
    d = tempfile.mkdtemp()
    for n, c in files.items():
        with open(os.path.join(d, n), "w") as fh:
            fh.write(c)
    return d


def kinds(rep):
    return {(f["kind"], f["tool"], f["where"]) for f in rep["findings"]}


class T(unittest.TestCase):
    def test_empty_pytest_ini_shadows_pyproject(self):
        d = mk({"pytest.ini": "", "pyproject.toml": "[tool.pytest.ini_options]\naddopts='-q'\ntestpaths=['t']\n"})
        r = cs.analyze(d)
        self.assertEqual(r["tools"]["pytest"]["winner"], "pytest.ini")
        f = [x for x in r["findings"] if x["tool"] == "pytest"][0]
        self.assertEqual((f["kind"], f["severity"], f["settings"]), ("shadowed", "high", 2))

    def test_flake8_in_pyproject_never_read(self):
        d = mk({"pyproject.toml": "[tool.flake8]\nmax-line-length=100\n"})
        self.assertIn(("never-read", "flake8", "pyproject.toml [tool.flake8]"), kinds(cs.analyze(d)))

    def test_mypy_wrong_setup_cfg_section(self):
        d = mk({"setup.cfg": "[tool:mypy]\nstrict = True\n"})
        self.assertIn(("never-read", "mypy", "setup.cfg [tool:mypy]"), kinds(cs.analyze(d)))

    def test_mypy_ini_shadows_pyproject(self):
        d = mk({"mypy.ini": "[mypy]\nstrict=True\n", "pyproject.toml": "[tool.mypy]\nwarn_unused_ignores=true\n"})
        r = cs.analyze(d)
        self.assertEqual(r["tools"]["mypy"]["winner"], "mypy.ini")
        self.assertIn(("shadowed", "mypy", "pyproject.toml [tool.mypy]"), kinds(r))

    def test_coveragerc_shadows_pyproject(self):
        d = mk({".coveragerc": "[run]\nbranch=True\n", "pyproject.toml": "[tool.coverage.report]\nfail_under=90\n"})
        self.assertIn(("shadowed", "coverage", "pyproject.toml [tool.coverage]"), kinds(cs.analyze(d)))

    def test_ruff_toml_shadows_pyproject(self):
        d = mk({"ruff.toml": "line-length=100\n", "pyproject.toml": "[tool.ruff]\nline-length=88\n[tool.ruff.lint]\nselect=['E']\n"})
        r = cs.analyze(d)
        self.assertEqual(r["tools"]["ruff"]["winner"], "ruff.toml")
        self.assertIn(("shadowed", "ruff", "pyproject.toml [tool.ruff]"), kinds(r))

    def test_black_in_setup_cfg(self):
        d = mk({"setup.cfg": "[black]\nline-length=100\n"})
        self.assertIn(("never-read", "black", "setup.cfg [black]"), kinds(cs.analyze(d)))

    def test_pytest_setup_cfg_wrong_section(self):
        d = mk({"setup.cfg": "[pytest]\naddopts=-q\n"})
        self.assertIn(("never-read", "pytest", "setup.cfg [pytest]"), kinds(cs.analyze(d)))

    def test_clean_project(self):
        d = mk({"pyproject.toml": "[tool.pytest.ini_options]\naddopts='-q'\n[tool.ruff]\nline-length=88\n", ".flake8": "[flake8]\nmax-line-length=88\n"})
        r = cs.analyze(d)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["tools"]["flake8"]["winner"], ".flake8 [flake8]")

    def test_cli_exit_and_json(self):
        d = mk({"pyproject.toml": "[tool.flake8]\nx=1\n"})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cs.main([d, "--json"])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(buf.getvalue())["findings"][0]["kind"], "never-read")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cs.main([d, "--fail-on", "never"]), 0)

    def test_isort_precedence(self):
        d = mk({".isort.cfg": "[settings]\nprofile=black\n", "setup.cfg": "[isort]\nline_length=100\n"})
        self.assertIn(("shadowed", "isort", "setup.cfg [isort]"), kinds(cs.analyze(d)))

    def test_parse_error_reported(self):
        d = mk({"pyproject.toml": "[tool.ruff\n"})
        self.assertTrue(cs.analyze(d)["errors"])


if __name__ == "__main__":
    unittest.main()
