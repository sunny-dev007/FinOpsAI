"""
Azure Scanner — Main Orchestrator
==================================
Entry point for the production Azure scanner.

Usage
-----
    # Full scan (all steps)
    python main.py scan

    # Individual steps
    python main.py scan --only inventory
    python main.py scan --only metrics
    python main.py scan --only costs

    # Summary report from DB
    python main.py report

    # Check connectivity
    python main.py check

CLI options
-----------
    --subscription   Override subscription from .env
    --output         table | json | csv
    --log-level      DEBUG | INFO | WARNING | ERROR
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.table import Table
from tabulate import tabulate

from config.settings import get_settings
from db.connection import close_db, get_session, init_db
from db.repository import get_scan_summary
from exporters.scan_report import generate_scan_report
from scanners.costs import run_costs_scan
from scanners.inventory import run_inventory_scan
from scanners.metrics import run_metrics_scan
from utils.logger import configure_logging, get_logger

app = typer.Typer(
    name="azure-scanner",
    help="Production-ready Azure infrastructure scanner",
    add_completion=False,
)
console = Console()
log = get_logger(__name__)


# ── orchestrator ───────────────────────────────────────────────────────────────

async def _orchestrate(
    steps: list[str],
    subscription_override: Optional[str] = None,
) -> dict:
    """
    Run the requested scan steps in sequence and collect results.

    Steps are run in order:
      inventory → metrics → costs → (AI export)

    Metrics and costs depend on inventory having run first
    (they read resource_ids from the DB). AI export runs last.

    close_db() is called here — inside the same event loop that created
    the connection pool — to avoid the 'Event loop is closed' teardown error
    that occurs when asyncio.run() is called a second time from finally blocks.
    """
    cfg = get_settings()
    # CLI path: pass the override explicitly rather than mutating the cached Settings object
    cli_sub_id = subscription_override or cfg.azure_subscription_id

    await init_db()

    results: dict[str, dict] = {}
    start_time = time.monotonic()

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        console=console,
        transient=False,
    ) as progress:

        # ── Step 1: Inventory ──────────────────────────────────────────────────
        if "inventory" in steps:
            task = progress.add_task("[cyan]Scanning resources (Resource Graph)…", total=None)
            try:
                # CLI path: pass a pre-selected list when --subscription is given
                cli_sub_list = [cli_sub_id] if cli_sub_id else None
                inv_result = await run_inventory_scan(subscription_ids=cli_sub_list)
                results["inventory"] = inv_result
                progress.update(task, completed=True, description="[green]✓ Inventory complete")
                console.print(
                    f"  [green]↳ {inv_result['resources']} resources across "
                    f"{inv_result['subscriptions']} subscription(s)"
                )
            except Exception as exc:
                progress.update(task, description="[red]✗ Inventory failed")
                log.error("step.inventory.failed", error=str(exc))
                console.print(f"  [red]✗ Inventory error: {exc}")

        # ── Get subscription IDs for downstream scanners ───────────────────────
        subscription_ids: list[str] = []
        if "inventory" in results:
            subscription_ids = results["inventory"].get("subscription_ids", [])
        if not subscription_ids and cli_sub_id:
            subscription_ids = [cli_sub_id]

        if not subscription_ids:
            log.warning("orchestrator.no_subscriptions_for_downstream_steps")

        # ── Step 2: Metrics ────────────────────────────────────────────────────
        if "metrics" in steps and subscription_ids:
            task = progress.add_task("[cyan]Collecting utilization metrics (Monitor)…", total=None)
            try:
                met_result = await run_metrics_scan(subscription_ids)
                results["metrics"] = met_result
                progress.update(task, description="[green]✓ Metrics complete")
                console.print(
                    f"  [green]↳ {met_result['metrics_rows']} metric rows "
                    f"across {met_result['resources_scanned']} resources"
                )
            except Exception as exc:
                progress.update(task, description="[red]✗ Metrics failed")
                log.error("step.metrics.failed", error=str(exc))
                console.print(f"  [red]✗ Metrics error: {exc}")

        # ── Step 3: Costs ──────────────────────────────────────────────────────
        if "costs" in steps and subscription_ids:
            task = progress.add_task("[cyan]Fetching billing data (Cost Management)…", total=None)
            try:
                cost_result = await run_costs_scan(subscription_ids)
                results["costs"] = cost_result
                progress.update(task, description="[green]✓ Costs complete")
                console.print(
                    f"  [green]↳ {cost_result['cost_rows']} billing rows "
                    f"| range: {cost_result['date_range']}"
                )
            except Exception as exc:
                progress.update(task, description="[red]✗ Costs failed")
                log.error("step.costs.failed", error=str(exc))
                console.print(f"  [red]✗ Costs error: {exc}")

    elapsed = time.monotonic() - start_time
    results["_elapsed_seconds"] = round(elapsed, 2)

    # ── Step 4: Generate AI-ready export files ─────────────────────────────────
    if subscription_ids:
        task = progress.add_task("[cyan]Generating AI context files…", total=None)
        try:
            export = await generate_scan_report(
                subscription_ids,
                scan_meta={"elapsed_seconds": round(elapsed, 2), "steps": steps},
            )
            results["ai_export"] = export
            progress.update(task, description="[green]✓ AI export complete")
            console.print(
                f"  [green]↳ {len(export.get('files_written', []))} files → "
                f"{export.get('export_dir', 'scan_exports/')}"
            )
            sig = export.get("signals_summary", {})
            if any(sig.values()):
                console.print(
                    f"  [yellow]↳ Signals: "
                    f"{sig.get('underutilised_compute', 0)} underutilised compute, "
                    f"{sig.get('idle_web_apps', 0)} idle apps, "
                    f"{sig.get('top_cost_drivers', 0)} cost drivers"
                )
        except Exception as exc:
            progress.update(task, description="[yellow]⚠ AI export skipped")
            log.warning("step.ai_export.failed", error=str(exc))
            console.print(f"  [yellow]⚠ AI export skipped: {exc}")

    # ── Graceful DB shutdown inside the SAME event loop ────────────────────────
    await close_db()

    return results


# ── CLI commands ───────────────────────────────────────────────────────────────

VALID_STEPS = ["inventory", "metrics", "costs"]


@app.command("scan")
def cmd_scan(
    only: Optional[str] = typer.Option(
        None,
        "--only",
        help=f"Run only one step: {' | '.join(VALID_STEPS)}",
    ),
    subscription: Optional[str] = typer.Option(
        None,
        "--subscription",
        "-s",
        help="Override AZURE_SUBSCRIPTION_ID from .env",
    ),
    output: str = typer.Option("table", "--output", "-o", help="table | json | csv"),
    log_level: str = typer.Option("INFO", "--log-level", help="DEBUG | INFO | WARNING | ERROR"),
) -> None:
    """Run the Azure infrastructure scanner (all steps or a single step)."""
    configure_logging(log_level.upper())

    if only and only not in VALID_STEPS:
        console.print(f"[red]Unknown step '{only}'. Choose from: {', '.join(VALID_STEPS)}")
        raise typer.Exit(code=1)

    steps = [only] if only else VALID_STEPS

    console.print(
        Panel.fit(
            f"[bold cyan]Azure Scanner[/bold cyan]\n"
            f"Steps: [yellow]{', '.join(steps)}[/yellow]\n"
            f"Started: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}",
            border_style="cyan",
        )
    )

    try:
        # close_db() is called inside _orchestrate — same event loop, no teardown error.
        results = asyncio.run(_orchestrate(steps, subscription_override=subscription))
    except KeyboardInterrupt:
        console.print("\n[yellow]Scan interrupted by user.")
        raise typer.Exit(code=130)
    except Exception as exc:
        console.print(f"\n[red bold]Scan failed: {exc}")
        log.exception("scan.failed")
        raise typer.Exit(code=1)

    elapsed = results.pop("_elapsed_seconds", 0)
    console.print(f"\n[bold green]Scan complete in {elapsed:.1f}s[/bold green]")

    if output == "json":
        console.print(json.dumps(results, indent=2, default=str))
    elif output == "table":
        _print_scan_summary_table(results)
    else:
        _print_scan_summary_csv(results)


@app.command("report")
def cmd_report(
    output: str = typer.Option("table", "--output", "-o"),
    log_level: str = typer.Option("INFO", "--log-level"),
) -> None:
    """Print a summary report from the database."""
    configure_logging(log_level.upper())

    async def _run():
        await init_db()
        async with get_session() as session:
            summary = await get_scan_summary(session)
        await close_db()  # inside the same event loop — no teardown error
        return summary

    try:
        summary = asyncio.run(_run())
    except Exception as exc:
        console.print(f"[red]Report failed: {exc}")
        raise typer.Exit(code=1)

    if output == "json":
        console.print(json.dumps(summary, indent=2, default=str))
        return

    table = Table(title="Azure Scanner — Database Summary", show_header=True, header_style="bold cyan")
    table.add_column("Metric", style="white")
    table.add_column("Value", style="bold yellow", justify="right")

    rows = [
        ("Total Subscriptions",      summary.get("total_subscriptions", 0)),
        ("Total Resource Groups",     summary.get("total_resource_groups", 0)),
        ("Total Resources",           summary.get("total_resources", 0)),
        ("Total Metric Rows",         summary.get("total_metric_rows", 0)),
        ("Billed Cost Rows",          summary.get("total_cost_rows", 0)),
        ("Total Cost (INR)",          f"₹{float(summary.get('total_cost_inr', 0) or 0):,.4f}"),
        ("Total Cost (USD approx)",   f"${float(summary.get('total_cost_usd', 0) or 0):,.4f}"),
    ]
    for label, val in rows:
        table.add_row(label, str(val))

    console.print(table)


@app.command("check")
def cmd_check(
    log_level: str = typer.Option("INFO", "--log-level"),
) -> None:
    """Verify Azure credentials and SQL Database connectivity."""
    configure_logging(log_level.upper())

    console.print("[cyan]Checking Azure connectivity…")
    try:
        from utils.auth import get_credential
        from azure.mgmt.subscription import SubscriptionClient

        cred = get_credential()
        client = SubscriptionClient(cred)
        subs = list(client.subscriptions.list())
        console.print(f"  [green]✓ Azure: {len(subs)} subscription(s) accessible")
        for s in subs:
            state_color = "green" if str(s.state).lower() == "enabled" else "yellow"
            console.print(
                f"    [{state_color}]• {s.display_name} ({s.subscription_id}) [{s.state}]"
            )
    except Exception as exc:
        console.print(f"  [red]✗ Azure auth failed: {exc}")

    console.print("[cyan]Checking SQL Database connectivity…")
    try:
        async def _check_db():
            await init_db()
            async with get_session() as session:
                from sqlalchemy import text
                result = await session.execute(text("SELECT @@VERSION"))
                version = result.scalar()
            await close_db()
            return version

        version = asyncio.run(_check_db())
        console.print(f"  [green]✓ SQL Database: {str(version)[:80]}…")
    except Exception as exc:
        console.print(f"  [red]✗ SQL Database failed: {exc}")


# ── output formatters ──────────────────────────────────────────────────────────

def _print_scan_summary_table(results: dict) -> None:
    table = Table(
        title="Scan Results Summary",
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("Step", style="white")
    table.add_column("Result", style="bold yellow")

    step_labels = {
        "inventory": [
            ("Resource Groups Scanned", "resource_groups"),
            ("Resources Discovered",    "resources"),
        ],
        "metrics":  [("Metric Rows Collected", "metrics_rows")],
        "costs":    [("Billing Rows Saved",    "cost_rows")],
    }

    for step, pairs in step_labels.items():
        if step in results:
            for label, key in pairs:
                table.add_row(label, str(results[step].get(key, "—")))
        else:
            label = pairs[0][0]
            table.add_row(label, "[dim]skipped")

    console.print(table)


def _print_scan_summary_csv(results: dict) -> None:
    rows = []
    for step, data in results.items():
        if isinstance(data, dict):
            for k, v in data.items():
                rows.append([step, k, v])
    print(tabulate(rows, headers=["step", "key", "value"], tablefmt="csv"))


# ── entrypoint ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app()
