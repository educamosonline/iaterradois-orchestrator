#!/usr/bin/env python3
"""
Terra Orchestrator CLI
Command-line interface for the Terra Orchestrator API
"""

import asyncio
import json
import sys
from pathlib import Path
from typing import Dict, Any, Optional
import httpx
import typer
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.progress import track
from rich import print as rprint
import jwt
from datetime import datetime, timedelta

app = typer.Typer(help="Terra Orchestrator CLI")
console = Console()

# Configuration
DEFAULT_BASE_URL = "http://localhost:8000"
CONFIG_FILE = Path.home() / ".terra-orchestrator" / "config.json"


class OrchestratorClient:
    """Client for Terra Orchestrator API"""

    def __init__(self, base_url: str, token: Optional[str] = None):
        self.base_url = base_url.rstrip('/')
        self.token = token
        self.client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {token}"} if token else {},
            timeout=30.0,
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.client.aclose()

    async def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        """Make HTTP request to API"""
        response = await self.client.request(method, f"/v1{path}", **kwargs)
        return response

    async def provision(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Provision new service"""
        response = await self.request("POST", "/provision", json=payload)
        return response.json()

    async def deploy(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Deploy service"""
        response = await self.request("POST", "/deploy", json=payload)
        return response.json()

    async def enable(self, host: str, reason: Optional[str] = None) -> Dict[str, Any]:
        """Enable service"""
        payload = {"host": host}
        if reason:
            payload["reason"] = reason
        response = await self.request("POST", "/enable", json=payload)
        return response.json()

    async def disable(self, host: str, reason: Optional[str] = None) -> Dict[str, Any]:
        """Disable service"""
        payload = {"host": host}
        if reason:
            payload["reason"] = reason
        response = await self.request("POST", "/disable", json=payload)
        return response.json()

    async def rollback(self, host: str, target_version: Optional[str] = None, force: bool = False) -> Dict[str, Any]:
        """Rollback service"""
        payload = {"host": host, "force": force}
        if target_version:
            payload["target_version"] = target_version
        response = await self.request("POST", "/rollback", json=payload)
        return response.json()

    async def rotate_secrets(self, host: str, secrets: Optional[list] = None, restart: bool = True) -> Dict[str, Any]:
        """Rotate secrets"""
        payload = {"host": host, "restart_service": restart}
        if secrets:
            payload["secrets"] = secrets
        response = await self.request("POST", "/rotate-secrets", json=payload)
        return response.json()

    async def deprovision(self, host: str, purge: bool = False, backup: bool = True, force: bool = False) -> Dict[str, Any]:
        """Deprovision service"""
        payload = {
            "host": host,
            "purge": purge,
            "backup": backup,
            "force": force,
        }
        response = await self.request("POST", "/deprovision", json=payload)
        return response.json()

    async def get_job(self, job_id: str) -> Dict[str, Any]:
        """Get job status"""
        response = await self.request("GET", f"/jobs/{job_id}")
        return response.json()

    async def list_jobs(self, **filters) -> Dict[str, Any]:
        """List jobs"""
        response = await self.request("GET", "/jobs", params=filters)
        return response.json()

    async def get_job_logs(self, job_id: str, tail: int = 100) -> Dict[str, Any]:
        """Get job logs"""
        response = await self.request("GET", f"/jobs/{job_id}/logs", params={"tail": tail})
        return response.json()

    async def health(self) -> Dict[str, Any]:
        """Get health status"""
        response = await self.request("GET", "/health")
        return response.json()


def load_config() -> Dict[str, Any]:
    """Load configuration from file"""
    if CONFIG_FILE.exists():
        return json.loads(CONFIG_FILE.read_text())
    return {}


def save_config(config: Dict[str, Any]):
    """Save configuration to file"""
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(config, indent=2))


def get_client(base_url: Optional[str] = None) -> OrchestratorClient:
    """Get configured client"""
    config = load_config()
    base_url = base_url or config.get("base_url", DEFAULT_BASE_URL)
    token = config.get("token")
    return OrchestratorClient(base_url, token)


async def wait_for_job(client: OrchestratorClient, job_id: str, show_logs: bool = True):
    """Wait for job to complete and optionally show logs"""
    console.print(f"⏳ Waiting for job {job_id} to complete...")

    while True:
        job = await client.get_job(job_id)
        status = job.get("status", "unknown")

        if status in ["succeeded", "failed", "cancelled"]:
            if status == "succeeded":
                console.print(f"✅ Job {job_id} completed successfully")
            else:
                console.print(f"❌ Job {job_id} {status}")

            if show_logs:
                logs_response = await client.get_job_logs(job_id)
                if logs_response.get("logs"):
                    console.print("\n📋 Job logs:")
                    console.print(Panel(logs_response["logs"], title="Logs"))

            break

        await asyncio.sleep(2)


# CLI Commands

@app.command()
def config(
    base_url: Optional[str] = typer.Option(None, help="API base URL"),
    token: Optional[str] = typer.Option(None, help="Authentication token"),
    show: bool = typer.Option(False, "--show", help="Show current configuration"),
):
    """Configure CLI settings"""
    if show:
        config_data = load_config()
        console.print("Current configuration:")
        console.print(json.dumps(config_data, indent=2))
        return

    config_data = load_config()

    if base_url:
        config_data["base_url"] = base_url
        console.print(f"✅ Set base URL: {base_url}")

    if token:
        config_data["token"] = token
        console.print("✅ Set authentication token")

    save_config(config_data)


@app.command()
def provision(
    host: str = typer.Argument(..., help="Host to provision"),
    service: str = typer.Argument(..., help="Service type (bff, agent, voice, frontend)"),
    version: str = typer.Option("latest", help="Service version"),
    port: Optional[int] = typer.Option(None, help="Internal port"),
    force: bool = typer.Option(False, help="Force provision even if DNS not ready"),
    dry_run: bool = typer.Option(False, help="Dry run mode"),
    wait: bool = typer.Option(True, help="Wait for completion"),
):
    """Provision a new service"""

    async def _provision():
        payload = {
            "host": host,
            "service": service,
            "version": version,
            "force": force,
            "dry_run": dry_run,
        }

        if port:
            payload["ports"] = {"internal": port}

        async with get_client() as client:
            try:
                result = await client.provision(payload)

                console.print(f"🚀 Provisioning started for {host}")
                console.print(f"Job ID: {result.get('job_id')}")

                if wait and not dry_run:
                    await wait_for_job(client, result["job_id"])

            except httpx.HTTPStatusError as e:
                console.print(f"❌ Error: {e.response.status_code} - {e.response.text}")
                sys.exit(1)

    asyncio.run(_provision())


@app.command()
def deploy(
    host: str = typer.Argument(..., help="Host to deploy"),
    version: str = typer.Argument(..., help="Version to deploy"),
    zero_downtime: bool = typer.Option(True, help="Zero downtime deployment"),
    timeout: int = typer.Option(60, help="Health check timeout"),
    wait: bool = typer.Option(True, help="Wait for completion"),
):
    """Deploy new version of service"""

    async def _deploy():
        payload = {
            "host": host,
            "version": version,
            "zero_downtime": zero_downtime,
            "health_check_timeout": timeout,
        }

        async with get_client() as client:
            try:
                result = await client.deploy(payload)

                console.print(f"🚀 Deployment started for {host}")
                console.print(f"Job ID: {result.get('job_id')}")

                if wait:
                    await wait_for_job(client, result["job_id"])

            except httpx.HTTPStatusError as e:
                console.print(f"❌ Error: {e.response.status_code} - {e.response.text}")
                sys.exit(1)

    asyncio.run(_deploy())


@app.command()
def enable(
    host: str = typer.Argument(..., help="Host to enable"),
    reason: Optional[str] = typer.Option(None, help="Reason for enabling"),
):
    """Enable a service"""

    async def _enable():
        async with get_client() as client:
            try:
                result = await client.enable(host, reason)
                console.print(f"✅ Enabled {host}")
                console.print(f"Job ID: {result.get('job_id')}")

            except httpx.HTTPStatusError as e:
                console.print(f"❌ Error: {e.response.status_code} - {e.response.text}")
                sys.exit(1)

    asyncio.run(_enable())


@app.command()
def disable(
    host: str = typer.Argument(..., help="Host to disable"),
    reason: Optional[str] = typer.Option(None, help="Reason for disabling"),
):
    """Disable a service"""

    async def _disable():
        async with get_client() as client:
            try:
                result = await client.disable(host, reason)
                console.print(f"🛑 Disabled {host}")
                console.print(f"Job ID: {result.get('job_id')}")

            except httpx.HTTPStatusError as e:
                console.print(f"❌ Error: {e.response.status_code} - {e.response.text}")
                sys.exit(1)

    asyncio.run(_disable())


@app.command()
def rollback(
    host: str = typer.Argument(..., help="Host to rollback"),
    version: Optional[str] = typer.Option(None, help="Target version (default: previous)"),
    force: bool = typer.Option(False, help="Force rollback"),
    wait: bool = typer.Option(True, help="Wait for completion"),
):
    """Rollback service to previous version"""

    async def _rollback():
        async with get_client() as client:
            try:
                result = await client.rollback(host, version, force)

                console.print(f"🔄 Rollback started for {host}")
                console.print(f"Job ID: {result.get('job_id')}")

                if wait:
                    await wait_for_job(client, result["job_id"])

            except httpx.HTTPStatusError as e:
                console.print(f"❌ Error: {e.response.status_code} - {e.response.text}")
                sys.exit(1)

    asyncio.run(_rollback())


@app.command()
def secrets(
    host: str = typer.Argument(..., help="Host to rotate secrets"),
    secret_names: Optional[str] = typer.Option(None, help="Comma-separated secret names"),
    restart: bool = typer.Option(True, help="Restart service after rotation"),
):
    """Rotate secrets for a service"""

    async def _secrets():
        secrets_list = secret_names.split(",") if secret_names else None

        async with get_client() as client:
            try:
                result = await client.rotate_secrets(host, secrets_list, restart)

                console.print(f"🔑 Secret rotation started for {host}")
                console.print(f"Job ID: {result.get('job_id')}")

            except httpx.HTTPStatusError as e:
                console.print(f"❌ Error: {e.response.status_code} - {e.response.text}")
                sys.exit(1)

    asyncio.run(_secrets())


@app.command()
def deprovision(
    host: str = typer.Argument(..., help="Host to deprovision"),
    purge: bool = typer.Option(False, help="Remove all data including volumes"),
    no_backup: bool = typer.Option(False, help="Skip backup creation"),
    force: bool = typer.Option(False, help="Force deprovisioning"),
    wait: bool = typer.Option(True, help="Wait for completion"),
):
    """Completely remove a service"""

    async def _deprovision():
        if not force:
            confirm = typer.confirm(
                f"⚠️  Are you sure you want to deprovision {host}? This action cannot be undone."
            )
            if not confirm:
                console.print("❌ Aborted")
                return

        async with get_client() as client:
            try:
                result = await client.deprovision(
                    host, purge=purge, backup=not no_backup, force=force
                )

                console.print(f"🗑️  Deprovisioning started for {host}")
                console.print(f"Job ID: {result.get('job_id')}")

                if wait:
                    await wait_for_job(client, result["job_id"])

            except httpx.HTTPStatusError as e:
                console.print(f"❌ Error: {e.response.status_code} - {e.response.text}")
                sys.exit(1)

    asyncio.run(_deprovision())


@app.command()
def jobs(
    status: Optional[str] = typer.Option(None, help="Filter by status"),
    host: Optional[str] = typer.Option(None, help="Filter by host"),
    service: Optional[str] = typer.Option(None, help="Filter by service"),
    limit: int = typer.Option(20, help="Number of jobs to show"),
):
    """List jobs"""

    async def _jobs():
        filters = {"per_page": limit}
        if status:
            filters["status"] = status
        if host:
            filters["host"] = host
        if service:
            filters["service"] = service

        async with get_client() as client:
            try:
                result = await client.list_jobs(**filters)

                table = Table(title="Jobs")
                table.add_column("ID", style="cyan")
                table.add_column("Type", style="blue")
                table.add_column("Host", style="green")
                table.add_column("Status", style="yellow")
                table.add_column("Created", style="magenta")

                for job in result.get("jobs", []):
                    table.add_row(
                        job["id"][:8],
                        job["type"],
                        job["host"],
                        job["status"],
                        job["created_at"][:19].replace("T", " ")
                    )

                console.print(table)

            except httpx.HTTPStatusError as e:
                console.print(f"❌ Error: {e.response.status_code} - {e.response.text}")
                sys.exit(1)

    asyncio.run(_jobs())


@app.command()
def job(
    job_id: str = typer.Argument(..., help="Job ID"),
    logs: bool = typer.Option(False, help="Show logs"),
    follow: bool = typer.Option(False, help="Follow job progress"),
):
    """Get job status and logs"""

    async def _job():
        async with get_client() as client:
            try:
                if follow:
                    await wait_for_job(client, job_id, show_logs=True)
                else:
                    job = await client.get_job(job_id)
                    console.print(json.dumps(job, indent=2))

                    if logs:
                        logs_response = await client.get_job_logs(job_id)
                        if logs_response.get("logs"):
                            console.print("\n📋 Logs:")
                            console.print(Panel(logs_response["logs"], title="Job Logs"))

            except httpx.HTTPStatusError as e:
                console.print(f"❌ Error: {e.response.status_code} - {e.response.text}")
                sys.exit(1)

    asyncio.run(_job())


@app.command()
def health():
    """Check orchestrator health"""

    async def _health():
        async with get_client() as client:
            try:
                result = await client.health()

                overall_status = result.get("status", "unknown")
                if overall_status == "healthy":
                    console.print("✅ Orchestrator is healthy")
                else:
                    console.print(f"⚠️  Orchestrator status: {overall_status}")

                # Show checks
                checks = result.get("checks", {})
                table = Table(title="Health Checks")
                table.add_column("Component", style="cyan")
                table.add_column("Status", style="green")

                for component, status in checks.items():
                    status_icon = "✅" if status else "❌"
                    table.add_row(component, f"{status_icon} {'OK' if status else 'FAILED'}")

                console.print(table)

                # Show jobs stats
                jobs_stats = result.get("jobs", {})
                if jobs_stats:
                    console.print(f"\n📊 Jobs: {json.dumps(jobs_stats, indent=2)}")

            except httpx.HTTPStatusError as e:
                console.print(f"❌ Error: {e.response.status_code} - {e.response.text}")
                sys.exit(1)

    asyncio.run(_health())


if __name__ == "__main__":
    app()