# Changelog

All notable changes to Loom are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] - 2026-12-13

First standalone release track after the hackathon: everything needed for a
stranger to install Loom from PyPI and get value in under five minutes.

### Added

- `loom doctor` — checks Python version, dependencies, store/graph state, MCP
  client registration, and the `loom` command; every problem prints the exact
  fix command (`loom/doctor.py`). `--json` output supported.
- `loom --version`.
- GitHub Actions CI: unit tests, graph checks, MCP smoke test, and wheel build
  on Python 3.11–3.12.
- GitHub Actions publish workflow (PyPI trusted publishing on `v*` tags).
- Unit tests under `tests/` (run with `python -m unittest discover`).
- PyPI metadata in `pyproject.toml` (project URLs, classifiers).

### Fixed

- Ingestion now tolerates UTF-8 BOMs (`utf-8-sig`) in Python/JS/TS sources and
  notes; BOM files from Windows editors were previously skipped silently.

### Changed

- Version bumped to `0.2.0` everywhere (`pyproject.toml`, `loom/__init__.py`,
  FastAPI app version).
- Distribution name is `loom-context-graph`: `loom-context` was already registered on
  PyPI by another project and `loom-graph` normalizes to the existing
  `loomgraph`, so the trusted publisher was configured for a screened free
  name instead.

### Notes

- Publishing to PyPI still requires a one-time trusted-publisher setup on
  pypi.org for this repository; see `.github/workflows/publish.yml`.
