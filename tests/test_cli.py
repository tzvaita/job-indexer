"""CLI commands that touch the database (network calls are not made here)."""

from __future__ import annotations

from typer.testing import CliRunner

from indexer.cli import app

runner = CliRunner()


def test_add_runs_and_guards(db: str) -> None:
    added = runner.invoke(app, ["add", "https://jobs.lever.co/spotify", "--company", "Spotify"])
    assert added.exit_code == 0, added.output
    assert "lever:spotify" in added.output

    listed = runner.invoke(app, ["runs"])
    assert listed.exit_code == 0, listed.output
    assert listed.output.startswith("  run")

    filtered = runner.invoke(app, ["runs", "lever:spotify"])
    assert filtered.exit_code == 0, filtered.output

    unknown = runner.invoke(app, ["run", "greenhouse:not-added-yet"])
    assert unknown.exit_code == 1
    assert "not a source yet" in unknown.output

    limited = runner.invoke(app, ["run", "lever:spotify", "--limit", "5"])
    assert limited.exit_code != 0  # --limit only with --dry-run


def test_platforms_lists_connectors() -> None:
    result = runner.invoke(app, ["platforms"])
    assert result.exit_code == 0
    assert "greenhouse" in result.output and "lever" in result.output
