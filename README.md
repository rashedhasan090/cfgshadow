# cfgshadow

Find Python tool settings that are **silently ignored**.

pytest, mypy, coverage, flake8, isort, ruff and black each pick **one** config file by their own precedence rules and never merge the rest. So these all look fine and do nothing:

- an empty `pytest.ini` left over from years ago, quietly overriding every option in `[tool.pytest.ini_options]`
- `[tool.flake8]` in `pyproject.toml` (flake8 doesn't read pyproject.toml)
- `[tool:mypy]` in `setup.cfg` (mypy wants `[mypy]`), or `[pytest]` in `setup.cfg` (pytest wants `[tool:pytest]`)
- `[tool.coverage.report] fail_under = 90` in pyproject while a `.coveragerc` exists
- a `ruff.toml` that makes every `[tool.ruff]` table in pyproject dead
- `[black]` in `setup.cfg` or `tox.ini`

## What's new here

Linters check the *contents* of one config file. cfgshadow replays each tool's *file discovery* across the whole project root, shows which file each tool actually uses, and reports every setting that never takes effect, ranked by severity:

| kind | meaning |
|---|---|
| `shadowed` | a lower-precedence file has settings but another file wins (HIGH if the winner is empty) |
| `never-read` | the tool never reads that file or section name |
| `empty-winner` | the selected config file sets nothing |

Offline, stdlib only (Python 3.11+ for `tomllib`), no imports of the tools themselves.

## Install

```bash
pip install git+https://github.com/rashedhasan090/cfgshadow
# or just copy cfgshadow.py
```

## Run

```bash
cfgshadow .                      # human report, exit 1 on medium+ findings
cfgshadow . --json               # machine-readable
cfgshadow . --tool pytest --tool mypy
cfgshadow . --fail-on high       # CI gate only on high severity
```

## Demo

```bash
python3 cfgshadow.py examples/messy
```

```
cfgshadow 0.1.0  root=examples/messy

effective config per tool:
  pytest    <- pytest.ini (0 settings)
  coverage  <- .coveragerc (1 settings)
  ruff      <- ruff.toml (1 settings)

[HIGH] never-read black: setup.cfg [black] (1 settings) - black only reads pyproject.toml
[HIGH] never-read flake8: pyproject.toml [tool.flake8] (1 settings) - flake8 does not read pyproject.toml (only via the Flake8-pyproject plugin)
[HIGH] never-read mypy: setup.cfg [tool:mypy] (1 settings) - mypy reads [mypy] in setup.cfg, not [tool:mypy]
[HIGH] shadowed pytest: pyproject.toml [tool.pytest] (2 settings) - pytest.ini wins but is empty, so these 2 setting(s) are dead
[MEDIUM] shadowed coverage: pyproject.toml [tool.coverage] (1 settings) - .coveragerc wins; tools never merge config files
[MEDIUM] shadowed ruff: pyproject.toml [tool.ruff] (1 settings) - ruff.toml wins; tools never merge config files
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Rules modeled (single project root)

- **pytest**: pytest.ini > .pytest.ini > pyproject.toml `[tool.pytest(.ini_options)]` > tox.ini `[pytest]` > setup.cfg `[tool:pytest]`; pytest.ini wins even when empty
- **mypy**: mypy.ini > .mypy.ini > pyproject.toml `[tool.mypy]` > setup.cfg `[mypy]`
- **coverage**: .coveragerc > setup.cfg `[coverage:*]` > tox.ini `[coverage:*]` > pyproject.toml `[tool.coverage]`
- **flake8**: setup.cfg > tox.ini > .flake8 (`[flake8]`); never pyproject.toml without a plugin
- **isort**: .isort.cfg > pyproject.toml > setup.cfg > tox.ini > .editorconfig
- **ruff**: .ruff.toml > ruff.toml > pyproject.toml `[tool.ruff]`
- **black**: pyproject.toml only

Limits: doesn't walk parent directories or follow `--config`/`--rcfile` flags, `extend` chains, or user-level configs. Precedence follows each tool's docs and may shift between tool versions.

## License

MIT
