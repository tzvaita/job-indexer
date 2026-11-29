"""Command line: `indexer add | run | run --dry-run | runs | seed | platforms | worker |
schedule | alerts | reindex-jobs`."""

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


def _fetch_context(connector: Connector, client: str | None = None) -> FetchContext:
    """For dry runs: in-process rate limit, no database needed. `client` tries another
    transport ("fingerprint": rung 2, "browser": rung 5) without changing any configuration."""
    settings = get_settings()
    transport = connector.transport.with_overrides({"client": client} if client else None)
    return FetchContext(
        user_agent=settings.user_agent,
        rate_per_host=transport.rate_per_host,
        timeout=settings.request_timeout,
        transport_rung=transport.rung,
        client=transport.client,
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
    client: Annotated[
        str | None,
        typer.Option(help="Dry run only: try another transport (fingerprint, browser)"),
    ] = None,
) -> None:
    """Refresh one source (or every source of a platform) and record the run."""
    if (target is None) == (platform is None):
        raise typer.BadParameter("give either a target or --platform")
    if dry_run_:
        if target is None:
            raise typer.BadParameter("--dry-run takes a target, not --platform")
        _dry_run(target, limit=limit, details=details, as_json=as_json, client=client)
        return
    if client is not None:
        raise typer.BadParameter("--client only works with --dry-run; use `indexer transport set`")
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
            from indexer.scheduler import make_fetch_context

            # Shares the per-host budget with any running worker.
            async with make_fetch_context(connector, source_id=source_id) as ctx:
                return await run_source(source_id, ctx, details=details)

        result = asyncio.run(go())
        failures += result.status == "failed"
        _print_run_line(result)
    raise typer.Exit(1 if failures else 0)


def _dry_run(
    target: str, *, limit: int | None, details: bool, as_json: bool, client: str | None = None
) -> None:
    source = _resolve(target)
    connector = get_connector(source.platform)

    async def go() -> RunResult:
        async with _fetch_context(connector, client) as ctx:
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


@app.command()
def worker(
    concurrency: Annotated[int, typer.Option(help="Source runs at once")] = 8,
    browser_concurrency: Annotated[
        int, typer.Option(help="Browser (rung 5) runs at once; each holds a Chromium", min=1)
    ] = 1,
) -> None:
    """Run the Procrastinate worker: the minute-by-minute manager plus source refreshes."""
    import logging

    from indexer.scheduler import run_workers

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run_workers(concurrency, browser_concurrency))


@app.command()
def schedule() -> None:
    """Queue every due source now (what the manager does each minute). Needs a worker."""
    from indexer.scheduler import app as queue_app
    from indexer.scheduler import enqueue_due

    async def go() -> list[int]:
        async with queue_app.open_async():
            return await enqueue_due(queue_app)

    queued = asyncio.run(go())
    typer.echo(f"queued {len(queued)} source(s)" + (f": {queued}" if queued else ""))


@app.command("seed-candidates")
def seed_candidates(
    platform: Annotated[str, typer.Argument(help="Platform slug")],
    csv_file: Annotated[Path, typer.Argument(help="Employer list: CSV with name,slug,url")],
    want: Annotated[int, typer.Option(help="Stop after this many boards with jobs")] = 50,
    max_tries: Annotated[int, typer.Option(help="Candidates to try at most")] = 150,
    sample_seed: Annotated[int, typer.Option(help="Shuffle seed (repeatable picks)")] = 1,
    first: Annotated[
        list[str] | None, typer.Option(help="Identifiers to try first (repeat the option)")
    ] = None,
    source_note: Annotated[str, typer.Option(help="Where the list came from")] = "",
    client: Annotated[
        str | None,
        typer.Option(help="Try candidates with another transport (fingerprint, browser)"),
    ] = None,
) -> None:
    """Dry-run candidate employers and write those with open jobs to seeds/<platform>.yaml."""
    import random
    from datetime import date

    from indexer.scheduler import make_fetch_context
    from indexer.seeding import (
        SAMPLE_SIZE,
        check_candidates,
        keep,
        read_candidates,
        write_seed_file,
    )

    connector = get_connector(platform)
    rows = read_candidates(csv_file)
    random.Random(sample_seed).shuffle(rows)
    if first:
        wanted = {f.lower() for f in first}
        rows = [r for r in rows if r["slug"].lower() in wanted] + [
            r for r in rows if r["slug"].lower() not in wanted
        ]

    def show(c) -> None:  # noqa: ANN001
        mark = "keep" if keep(c) else "skip"
        sample = f" sample valid {c.valid}/{c.valid + c.invalid}" if c.listed else ""
        typer.echo(
            f"{mark} {c.identifier:<40} {c.status:<8} jobs={c.listed}{sample} {c.error or ''}"
        )

    results = asyncio.run(
        check_candidates(
            platform,
            rows,
            want=want,
            max_tries=max_tries,
            # The worker's per-host budget, shared through Postgres: trying candidates
            # while the worker runs mustn't double the rate at a host (CLAUDE.md section 8).
            make_ctx=lambda: make_fetch_context(connector, client=client),
            on_result=show,
        )
    )
    kept = [c for c in results if keep(c)]
    header = [
        f"{connector.name} employers. Checked live on {date.today():%Y-%m-%d} with"
        " `indexer seed-candidates`: each listed at least one job (count after #)"
        f" and a sample of {SAMPLE_SIZE} passed validation.",
    ]
    if source_note:
        header.append(f"Candidates from {source_note}.")
    added = write_seed_file(SEEDS_DIR / f"{platform}.yaml", platform, kept, header)
    tried = len(results)
    typer.echo(
        f"{platform}: tried {tried}, {len(kept)} with jobs, {added} added to seeds/{platform}.yaml"
    )


transport_app = typer.Typer(help="Show or set a platform's or source's transport (rung).")
app.add_typer(transport_app, name="transport")


@transport_app.command("show")
def transport_show() -> None:
    """Platforms and sources whose transport is configured away from their default."""
    from sqlalchemy import select

    from indexer.db import session_scope
    from indexer.models import Platform, Source

    with session_scope() as session:
        for slug, transport in session.execute(select(Platform.slug, Platform.transport)):
            if (transport or {}).get("override"):
                typer.echo(f"platform {slug}: {transport['override']}")
        rows = session.execute(
            select(Platform.slug, Source.identifier, Source.transport_override)
            .join(Platform)
            .where(Source.transport_override.is_not(None))
        )
        for slug, identifier, override in rows:
            typer.echo(f"source {slug}:{identifier}: {override}")


@transport_app.command("set")
def transport_set(
    target: Annotated[str, typer.Argument(help="platform:identifier, or a platform slug")],
    client: Annotated[
        str, typer.Argument(help="http (rung 1), fingerprint (rung 2), browser (rung 5) or default")
    ],
) -> None:
    """Set a source's (or a whole platform's) client. A person's decision after an alert:
    nothing escalates automatically (CLAUDE.md section 7)."""
    from sqlalchemy import select

    from indexer.db import session_scope
    from indexer.models import Platform, Source

    if client not in ("http", "fingerprint", "browser", "default"):
        raise typer.BadParameter("client must be http, fingerprint, browser or default")
    with session_scope() as session:
        if ":" in target:
            ref = _resolve(target)
            source = session.scalars(
                select(Source).join(Platform)
                .where(Platform.slug == ref.platform, Source.identifier == ref.identifier.lower())
            ).first()  # fmt: skip
            if source is None:
                raise typer.BadParameter(f"{target} is not a source")
            override = dict(source.transport_override or {})
            override.pop("client", None)
            if client != "default":
                override["client"] = client
            source.transport_override = override or None
            typer.echo(f"source {target}: {source.transport_override or 'default'}")
        else:
            platform = session.scalars(select(Platform).where(Platform.slug == target)).first()
            if platform is None:
                raise typer.BadParameter(f"no platform {target!r}")
            settings = dict(platform.transport or {})
            override = dict(settings.get("override") or {})
            override.pop("client", None)
            if client != "default":
                override["client"] = client
            settings["override"] = override or None
            platform.transport = settings
            typer.echo(f"platform {target}: {override or 'default'}")


@app.command("export-checklist")
def export_checklist(
    output: Annotated[Path, typer.Option(help="Where to write the Markdown.")] = Path(
        "docs/coverage.md"
    ),
) -> None:
    """Write the coverage checklist (status, live examples, last ok run, jobs) to Markdown."""
    from datetime import UTC, datetime

    from indexer.checklist import checklist, markdown
    from indexer.db import session_scope

    with session_scope() as session:
        rows = checklist(session)
    output.write_text(markdown(rows, datetime.now(UTC)))
    working = sum(1 for r in rows if r.sources_ok >= 3)
    typer.echo(f"{output}: {len(rows)} platforms, {working} with three or more working sources")


@app.command("smoke-export")
def smoke_export(
    output: Annotated[Path, typer.Argument(help="Where to write the target list (JSON lines)")],
    per_platform: Annotated[int, typer.Option(help="Sources per platform")] = 2,
) -> None:
    """List sources whose latest run was ok, per platform, for `indexer smoke` elsewhere."""
    from indexer.db import session_scope
    from indexer.smoke import dump, export_targets

    with session_scope() as session:
        targets = export_targets(session, per_platform)
    output.write_text(dump(targets))
    platforms = len({t.platform for t in targets})
    typer.echo(f"{output}: {len(targets)} sources on {platforms} platforms")


@app.command()
def smoke(
    targets_file: Annotated[Path, typer.Argument(help="Target list from `indexer smoke-export`")],
    limit: Annotated[int, typer.Option(help="Postings to read per source")] = 3,
    parallel: Annotated[int, typer.Option(help="Platforms at once")] = 6,
    output: Annotated[Path | None, typer.Option(help="Also write the report here")] = None,
    shared_limits: Annotated[
        bool, typer.Option(help="Share per-host limits with a worker on this database")
    ] = False,
) -> None:
    """Dry-run every listed source (writes nothing): does this machine read the same sites?"""
    from indexer.smoke import load, report
    from indexer.smoke import smoke as run_smoke

    targets = load(targets_file.read_text())
    outcomes = asyncio.run(
        run_smoke(targets, limit=limit, parallel=parallel, shared_limits=shared_limits)
    )
    text = report(outcomes)
    if output is not None:
        output.write_text(text)
    typer.echo(text, nl=False)


@app.command("reindex-jobs")
def reindex_jobs() -> None:
    """Create missing jobs and refresh every job's fields and search index."""
    from indexer.db import session_scope
    from indexer.jobs import reindex_all

    with session_scope() as session:
        n = reindex_all(session)
    typer.echo(f"reindexed {n} posting(s)")


alerts_app = typer.Typer(help="List and handle alerts.", no_args_is_help=False)
app.add_typer(alerts_app, name="alerts")


@alerts_app.callback(invoke_without_command=True)
def alerts_list(
    ctx: typer.Context,
    show_all: Annotated[bool, typer.Option("--all", help="Include resolved alerts")] = False,
) -> None:
    """List unresolved alerts (or all with --all)."""
    if ctx.invoked_subcommand is not None:
        return
    from indexer.db import session_scope
    from indexer.models import Alert, Platform, Source

    with session_scope() as session:
        query = (
            select(Alert, Source.identifier, Platform.slug)
            .outerjoin(Source, Alert.source_id == Source.id)
            .outerjoin(Platform, Alert.platform_id == Platform.id)
            .order_by(Alert.id.desc())
        )
        if not show_all:
            query = query.where(Alert.status != "resolved")
        rows = session.execute(query).all()
    if not rows:
        typer.echo("no alerts")
    for alert, identifier, slug in rows:
        where = f"{slug}:{identifier}" if identifier else "-"
        typer.echo(
            f"{alert.id:>5}  {alert.status:<12} {alert.type:<18} {where:<28} "
            f"x{alert.count}  run {alert.run_id}  {json.dumps(alert.details)}"
        )


@alerts_app.command("ack")
def alerts_ack(alert_id: int, note: Annotated[str | None, typer.Option()] = None) -> None:
    """Acknowledge an alert: seen, being looked at."""
    from indexer.alerts import set_status
    from indexer.db import session_scope

    with session_scope() as session:
        set_status(session, alert_id, "acknowledged", note)
    typer.echo(f"alert {alert_id} acknowledged")


@alerts_app.command("resolve")
def alerts_resolve(alert_id: int, note: Annotated[str | None, typer.Option()] = None) -> None:
    """Resolve an alert. Held closures stay held; use `release` to apply them."""
    from indexer.alerts import set_status
    from indexer.db import session_scope

    with session_scope() as session:
        set_status(session, alert_id, "resolved", note)
    typer.echo(f"alert {alert_id} resolved")


@alerts_app.command("release")
def alerts_release(alert_id: int, note: Annotated[str | None, typer.Option()] = None) -> None:
    """Accept a held drop: close the postings the held run found missing."""
    from indexer.closures import release_held_closures
    from indexer.db import session_scope

    try:
        with session_scope() as session:
            closed = release_held_closures(session, alert_id, note)
    except (LookupError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    typer.echo(f"alert {alert_id} released: {closed} posting(s) closed")


keys_app = typer.Typer(help="Make, list and revoke API keys for /v1.", no_args_is_help=True)
app.add_typer(keys_app, name="api-keys")


@keys_app.command("create")
def keys_create(
    name: Annotated[str, typer.Argument(help="Who or what the key is for")],
    per_minute: Annotated[int, typer.Option(help="Requests a minute", min=1)] = 600,
) -> None:
    """Make a key. It is printed once; only its hash is stored."""
    from indexer.auth import create_api_key
    from indexer.db import session_scope

    with session_scope() as session:
        row, key = create_api_key(session, name, per_minute)
        key_id = row.id
    typer.echo(f"key {key_id} ({name}, {per_minute}/min). Store it now; it is not shown again:")
    typer.echo(key)


@keys_app.command("list")
def keys_list() -> None:
    """List keys (never the keys themselves)."""
    from indexer.db import session_scope
    from indexer.models import ApiKey

    with session_scope() as session:
        rows = session.scalars(select(ApiKey).order_by(ApiKey.id)).all()
        if not rows:
            typer.echo("no API keys")
        for k in rows:
            state = f"revoked {k.revoked_at:%Y-%m-%d}" if k.revoked_at else "live"
            used = f"{k.last_used_at:%Y-%m-%d %H:%M}" if k.last_used_at else "never"
            typer.echo(
                f"{k.id:>4}  {k.prefix}…  {k.name:<30} {k.per_minute:>6}/min  "
                f"used {used:<16}  {state}"
            )


@keys_app.command("revoke")
def keys_revoke(key_id: int) -> None:
    """Revoke a key at once."""
    from indexer.auth import revoke_api_key
    from indexer.db import session_scope

    try:
        with session_scope() as session:
            revoke_api_key(session, key_id)
    except LookupError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    typer.echo(f"key {key_id} revoked")


# --- output ------------------------------------------------------------------------


def _print_run_line(r: RunResult) -> None:
    name = f"{r.source.platform}:{r.source.identifier}"
    if r.status == "failed":
        typer.echo(f"run {r.run_id} {name}: failed — {r.error_class}: {r.error}")
        return
    held = f"  CLOSURES HELD ({r.closures_held})" if r.closures_held else ""
    typer.echo(
        f"run {r.run_id} {name}: {r.status}  seen {len(r.present_ids)}  new {r.new}  "
        f"changed {r.changed}  unchanged {r.unchanged}  missing {r.missing}  "
        f"closed {r.closed}  reopened {r.reopened}  invalid {len(r.invalid)}  "
        f"{f'gone {r.gone}  ' if r.gone else ''}"
        f"details {r.detail_requests}  requests {r.requests}{held}"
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
        f"invalid {len(result.invalid)}, detail failures {result.detail_failures}"
        + (f", gone {result.gone}" if result.gone else ""),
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
