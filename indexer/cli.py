"""Command line: `indexer add | run | run --dry-run | runs | seed | platforms`."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy import select

from indexer.config import get_settings
from indexer.connectors import CONNECTORS, detect_source, get_connector
from indexer.connectors.base import Connector, SourceRef
from indexer.pipeline import RunResult, dry_run, run_source
from indexer.records import REQUIRED_FIELDS, JobRecord
from indexer.transport import FetchContext

app = typer.Typer(help="Job board indexer.", no_args_is_help=True, add_completion=False)

SEEDS_DIR = Path(__file__).resolve().parent.parent / "seeds"


def _resolve(target: str) -> SourceRef:
    """Accept a career-page URL, or `platform:identifier`."""
    if "://" not in target and ":" in target:
        platform, identifier = target.split(":", 1)
        try:
            get_connector(platform)
        except KeyError as exc:
            raise typer.BadParameter(str(exc)) from None
        return SourceRef(platform=platform, identifier=identifier.strip().lower())
    ref = detect_source(target)
    if ref is None:
        raise typer.BadParameter(f"no connector recognises {target!r}")
    return ref


def _fetch_context(connector: Connector) -> FetchContext:
    settings = get_settings()
    return FetchContext(
        user_agent=settings.user_agent,
        rate_per_host=connector.transport.rate_per_host,
        timeout=settings.request_timeout,
    )


@app.command()
def add(
    url: Annotated[str, typer.Argument(help="Career-page URL or platform:identifier")],
    company: Annotated[str | None, typer.Option(help="Company name")] = None,
) -> None:
    """Add a source (an employer's career page or a job board)."""
    from indexer.db import session_scope
    from indexer.sources import upsert_source

    ref = _resolve(url)
    with session_scope() as session:
        source_id = upsert_source(session, ref, company_name=company)
    typer.echo(f"source {source_id}: {ref.platform}:{ref.identifier}")


@app.command()
def run(
    target: Annotated[
        str | None, typer.Argument(help="Career-page URL or platform:identifier")
    ] = None,
    platform: Annotated[
        str | None, typer.Option(help="Run every active source of this platform")
    ] = None,
    dry_run_: Annotated[
        bool, typer.Option("--dry-run", help="Fetch and print; write nothing")
    ] = False,
    limit: Annotated[
        int | None, typer.Option(help="Dry run only: process at most N postings")
    ] = None,
    details: Annotated[
        bool, typer.Option("--details/--no-details", help="Fetch per-job detail (salary etc.)")
    ] = True,
    as_json: Annotated[
        bool, typer.Option("--json", help="Dry run: print records as JSON lines")
    ] = False,
) -> None:
    """Refresh one source (or every source of a platform) and record the run."""
    if (target is None) == (platform is None):
        raise typer.BadParameter("give either a target or --platform")
    if dry_run_:
        if target is None:
            raise typer.BadParameter("--dry-run takes a target, not --platform")
        _dry_run(target, limit=limit, details=details, as_json=as_json)
        return
    if limit is not None:
        # A truncated run would make every unlisted posting look missing.
        raise typer.BadParameter("--limit only works with --dry-run")

    from indexer.db import session_scope
    from indexer.models import Platform, Source
    from indexer.sources import find_source

    with session_scope() as session:
        if target is not None:
            ref = _resolve(target)
            found = find_source(session, ref.platform, ref.identifier)
            if found is None:
                typer.echo(
                    f"{ref.platform}:{ref.identifier} is not a source yet. "
                    f"Add it with `indexer add {target}` or `indexer seed`.",
                    err=True,
                )
                raise typer.Exit(1)
            jobs = [(found.id, ref.platform)]
        else:
            get_connector(platform)
            jobs = list(
                session.execute(
                    select(Source.id, Platform.slug)
                    .join(Platform)
                    .where(Platform.slug == platform, Source.active)
                    .order_by(Source.identifier)
                ).tuples()
            )

    failures = 0
    for source_id, slug in jobs:
        connector = get_connector(slug)

        async def go(source_id: int = source_id, connector: Connector = connector) -> RunResult:
            async with _fetch_context(connector) as ctx:
                return await run_source(source_id, ctx, details=details)

        result = asyncio.run(go())
        failures += result.status == "failed"
        _print_run_line(result)
    raise typer.Exit(1 if failures else 0)


def _dry_run(target: str, *, limit: int | None, details: bool, as_json: bool) -> None:
    source = _resolve(target)
    connector = get_connector(source.platform)

    async def go() -> RunResult:
        async with _fetch_context(connector) as ctx:
            return await dry_run(connector, source, ctx, details=details, limit=limit)

    result = asyncio.run(go())
    for record in result.records:
        if as_json:
            sys.stdout.write(record.model_dump_json() + "\n")
        else:
            _print_record(record)
    _print_summary(result, connector.provides)
    raise typer.Exit(0 if result.status != "failed" and not result.invalid else 1)


@app.command()
def runs(
    limit: Annotated[int, typer.Option(help="How many runs")] = 20,
    target: Annotated[
        str | None, typer.Argument(help="Only this source (URL or platform:identifier)")
    ] = None,
) -> None:
    """Show recent runs, newest first."""
    from indexer.db import session_scope
    from indexer.models import Platform, Run, Source

    with session_scope() as session:
        query = (
            select(Run, Source.identifier, Platform.slug)
            .select_from(Run)
            .join(Source, Run.source_id == Source.id)
            .join(Platform, Source.platform_id == Platform.id)
        )
        if target:
            ref = _resolve(target)
            query = query.where(Platform.slug == ref.platform, Source.identifier == ref.identifier)
        rows = session.execute(query.order_by(Run.id.desc()).limit(limit)).all()
    typer.echo(
        f"{'run':>5}  {'started (UTC)':<19}  {'source':<28} {'status':<8} "
        f"{'seen':>5} {'new':>5} {'chg':>5} {'same':>5} {'miss':>5} {'req':>4}  error"
    )
    for r, identifier, slug in rows:
        same = r.seen_count - r.new_count - r.changed_count if r.status != "failed" else 0
        typer.echo(
            f"{r.id:>5}  {r.started_at:%Y-%m-%d %H:%M:%S}  {slug + ':' + identifier:<28} "
            f"{r.status:<8} {r.seen_count:>5} {r.new_count:>5} {r.changed_count:>5} "
            f"{same:>5} {r.missing_count:>5} {r.requests:>4}  {r.error_class or ''}"
        )


@app.command()
def platforms() -> None:
    """List platforms that have a connector."""
    for slug, c in sorted(CONNECTORS.items()):
        typer.echo(f"{slug:<20} {c.kind:<6} {c.family:<14} rung {c.transport.rung}")


@app.command()
def seed(
    platform: Annotated[str | None, typer.Argument(help="Only this platform")] = None,
) -> None:
    """Upsert platforms and sources from seeds/<platform>.yaml into the database."""
    from indexer.seeding import seed_database

    files = sorted(SEEDS_DIR.glob(f"{platform or '*'}.yaml"))
    if not files:
        typer.echo("no seed files found", err=True)
        raise typer.Exit(1)
    for path, (p, s) in seed_database(files):
        typer.echo(f"{path.name}: {p} platform(s), {s} source(s) upserted")


# --- output ------------------------------------------------------------------------


def _print_run_line(r: RunResult) -> None:
    name = f"{r.source.platform}:{r.source.identifier}"
    if r.status == "failed":
        typer.echo(f"run {r.run_id} {name}: failed — {r.error_class}: {r.error}")
        return
    typer.echo(
        f"run {r.run_id} {name}: {r.status}  seen {len(r.present_ids)}  new {r.new}  "
        f"changed {r.changed}  unchanged {r.unchanged}  missing {r.missing}  "
        f"invalid {len(r.invalid)}  details {r.detail_requests}  requests {r.requests}"
    )


def _print_record(r: JobRecord) -> None:
    salary = ""
    if r.salary:
        lo = f"{r.salary.min:,.0f}" if r.salary.min is not None else "?"
        hi = f"{r.salary.max:,.0f}" if r.salary.max is not None else "?"
        period = f"/{r.salary.period}" if r.salary.period else ""
        salary = f"{lo}–{hi} {r.salary.currency or ''} {period}"
    typer.echo(f"\n[{r.external_id}] {r.title} — {r.company}")
    typer.echo(
        f"  location:  {r.location}"
        + (f"  (+{len(r.locations) - 1} more)" if len(r.locations) > 1 else "")
    )
    posted = f"   posted: {r.posted_at:%Y-%m-%d}" if r.posted_at else ""
    typer.echo(f"  remote:    {r.remote}   type: {r.employment_type}{posted}")
    if salary:
        typer.echo(f"  salary:    {salary.strip()}")
    typer.echo(f"  req id:    {r.requisition_id}")
    typer.echo(f"  source:    {r.source_url}")
    typer.echo(f"  apply:     {r.apply_url}")
    snippet = r.description_text[:160].replace("\n", " ")
    typer.echo(f"  text:      {snippet}…  ({len(r.description_text):,} chars)")


def _print_summary(result: RunResult, provides: dict[str, bool]) -> None:
    out = sys.stderr
    print("\n" + "=" * 60, file=out)
    print(f"source     {result.source.platform}:{result.source.identifier}", file=out)
    print(f"status     {result.status}  complete={result.complete}", file=out)
    if result.error:
        print(f"error      {result.error_class}: {result.error}", file=out)
    print(
        f"jobs       listed {result.listed}, valid {len(result.records)}, "
        f"invalid {len(result.invalid)}, detail failures {result.detail_failures}",
        file=out,
    )
    print(
        f"transport  rung {result.transport_rung}, {result.requests} requests, "
        f"{result.bytes:,} bytes",
        file=out,
    )
    coverage = result.coverage()
    if coverage:
        print("coverage", file=out)
        for name, share in coverage.items():
            required = name in REQUIRED_FIELDS
            tag = "required" if required else ("provided" if provides.get(name) else "not provided")
            flag = "  <-- MISSING" if required and share < 1 else ""
            print(f"  {name:<18} {share:6.1%}  ({tag}){flag}", file=out)
    for bad in result.invalid[:10]:
        print(f"invalid {bad.external_id}: {'; '.join(bad.errors)}", file=out)
    print(
        json.dumps(
            {"status": result.status, "valid": len(result.records), "invalid": len(result.invalid)}
        ),
        file=out,
    )


if __name__ == "__main__":
    app()
