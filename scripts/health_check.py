#!/usr/bin/env python3
"""
SRE Health Check & Auto-Remediation
Author: Mohankumar Sekar | Senior SRE
Checks service health, logs results, and triggers PagerDuty alerts on failure.
"""

import json
import sys
import os
import requests
import boto3
import subprocess
from datetime import datetime, timezone
from dataclasses import dataclass, asdict
from typing import Optional


@dataclass
class HealthResult:
    url:        str
    status:     int
    latency_ms: float
    healthy:    bool
    error:      Optional[str] = None
    timestamp:  str = ""

    def __post_init__(self):
        self.timestamp = datetime.now(timezone.utc).isoformat()


def check_endpoint(url: str, timeout: int = 10) -> HealthResult:
    """Check a single HTTP endpoint and return health result."""
    try:
        resp = requests.get(url, timeout=timeout)
        return HealthResult(
            url=url,
            status=resp.status_code,
            latency_ms=round(resp.elapsed.total_seconds() * 1000, 2),
            healthy=resp.status_code < 400,
        )
    except requests.exceptions.Timeout:
        return HealthResult(url=url, status=0, latency_ms=timeout * 1000,
                            healthy=False, error="Timeout")
    except Exception as e:
        return HealthResult(url=url, status=0, latency_ms=0,
                            healthy=False, error=str(e))


def trigger_pagerduty_alert(result: HealthResult, routing_key: str) -> bool:
    """Send a PagerDuty alert for a failed health check."""
    payload = {
        "routing_key": routing_key,
        "event_action": "trigger",
        "dedup_key": f"health-check-{result.url}",
        "payload": {
            "summary": f"Health check failed: {result.url}",
            "severity": "critical",
            "source": "sre-health-check",
            "custom_details": asdict(result),
        },
    }
    try:
        resp = requests.post(
            "https://events.pagerduty.com/v2/enqueue",
            json=payload, timeout=10
        )
        return resp.status_code == 202
    except Exception as e:
        print(f"[ERROR] PagerDuty alert failed: {e}", file=sys.stderr)
        return False


def scale_deployment(namespace: str, deployment: str, replicas: int) -> bool:
    """Auto-remediation: scale a K8s deployment."""
    try:
        cmd = [
            "kubectl", "scale", "deployment", deployment,
            f"--replicas={replicas}", f"--namespace={namespace}"
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            print(f"[INFO] Scaled {deployment} to {replicas} replicas")
            return True
        else:
            print(f"[ERROR] Scale failed: {result.stderr}", file=sys.stderr)
            return False
    except Exception as e:
        print(f"[ERROR] Scale error: {e}", file=sys.stderr)
        return False


def log_to_cloudwatch(results: list[HealthResult], log_group: str) -> None:
    """Push health check results to AWS CloudWatch Logs."""
    try:
        client = boto3.client("logs", region_name=os.getenv("AWS_REGION", "ap-south-1"))
        events = [
            {
                "timestamp": int(datetime.now().timestamp() * 1000),
                "message": json.dumps(asdict(r)),
            }
            for r in results
        ]
        client.put_log_events(
            logGroupName=log_group,
            logStreamName=f"health-check-{datetime.now().strftime('%Y-%m-%d')}",
            logEvents=events,
        )
    except Exception as e:
        print(f"[WARN] CloudWatch logging failed: {e}", file=sys.stderr)


def main(endpoints: list[str]) -> int:
    """Run health checks and handle failures."""
    pd_key   = os.getenv("PAGERDUTY_ROUTING_KEY", "")
    log_group = os.getenv("CLOUDWATCH_LOG_GROUP", "/sre/health-checks")

    print(f"\n[{datetime.now().isoformat()}] Running health checks on {len(endpoints)} endpoints\n")

    results = [check_endpoint(ep) for ep in endpoints]

    for r in results:
        status_icon = "✅" if r.healthy else "❌"
        print(f"{status_icon}  {r.url:<50} {r.status}  {r.latency_ms}ms")

    failed = [r for r in results if not r.healthy]
    high_latency = [r for r in results if r.healthy and r.latency_ms > 1000]

    if failed:
        print(f"\n⚠️  {len(failed)} endpoint(s) UNHEALTHY")
        for r in failed:
            print(f"   → {r.url} — {r.error or r.status}")
            if pd_key:
                sent = trigger_pagerduty_alert(r, pd_key)
                print(f"   {'✅' if sent else '❌'} PagerDuty alert {'sent' if sent else 'failed'}")

    if high_latency:
        print(f"\n⚡ {len(high_latency)} endpoint(s) with HIGH LATENCY (>1000ms)")
        for r in high_latency:
            print(f"   → {r.url}: {r.latency_ms}ms")

    log_to_cloudwatch(results, log_group)
    print(f"\nSummary: {len(results) - len(failed)}/{len(results)} healthy\n")

    return 1 if failed else 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python health_check.py <url1> [url2 ...]")
        sys.exit(1)
    sys.exit(main(sys.argv[1:]))
