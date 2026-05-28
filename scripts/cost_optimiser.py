#!/usr/bin/env python3
"""
AWS Cost Optimisation — EC2 rightsizing & idle resource finder
Author: Mohankumar Sekar | Senior SRE
Identifies oversized EC2 instances and unattached EBS volumes.
Saved ~20% monthly cloud cost in production.
"""

import boto3
import json
from datetime import datetime, timedelta, timezone
from collections import defaultdict


def get_ec2_cpu_avg(client_cw, instance_id: str, days: int = 14) -> float:
    """Get average CPU utilisation for an EC2 instance over N days."""
    end   = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    try:
        resp = client_cw.get_metric_statistics(
            Namespace="AWS/EC2",
            MetricName="CPUUtilization",
            Dimensions=[{"Name": "InstanceId", "Value": instance_id}],
            StartTime=start, EndTime=end,
            Period=86400,  # daily
            Statistics=["Average"],
        )
        if resp["Datapoints"]:
            return round(sum(d["Average"] for d in resp["Datapoints"]) / len(resp["Datapoints"]), 2)
    except Exception:
        pass
    return 0.0


def find_oversized_instances(region: str = "ap-south-1", cpu_threshold: float = 10.0) -> list:
    """Find EC2 instances with average CPU below threshold (likely oversized)."""
    ec2 = boto3.client("ec2", region_name=region)
    cw  = boto3.client("cloudwatch", region_name=region)

    resp      = ec2.describe_instances(Filters=[{"Name": "instance-state-name", "Values": ["running"]}])
    instances = [i for r in resp["Reservations"] for i in r["Instances"]]

    oversized = []
    for inst in instances:
        iid  = inst["InstanceId"]
        itype = inst["InstanceType"]
        name  = next((t["Value"] for t in inst.get("Tags", []) if t["Key"] == "Name"), "unnamed")
        cpu   = get_ec2_cpu_avg(cw, iid)
        if cpu < cpu_threshold:
            oversized.append({
                "instance_id":   iid,
                "instance_type": itype,
                "name":          name,
                "avg_cpu_14d":   cpu,
                "recommendation": "Downsize or schedule for termination",
            })

    return oversized


def find_unattached_volumes(region: str = "ap-south-1") -> list:
    """Find unattached EBS volumes (paying for nothing)."""
    ec2  = boto3.client("ec2", region_name=region)
    resp = ec2.describe_volumes(Filters=[{"Name": "status", "Values": ["available"]}])
    return [
        {
            "volume_id":    v["VolumeId"],
            "size_gb":      v["Size"],
            "volume_type":  v["VolumeType"],
            "monthly_cost_estimate": round(v["Size"] * 0.10, 2),  # ~$0.10/GB for gp3
            "created":      v["CreateTime"].isoformat(),
        }
        for v in resp["Volumes"]
    ]


def main():
    region = "ap-south-1"
    print(f"\n{'='*60}")
    print(f" AWS Cost Optimisation Report — {datetime.now().strftime('%Y-%m-%d')}")
    print(f" Region: {region}")
    print(f"{'='*60}\n")

    print("🔍 Scanning for oversized EC2 instances (avg CPU < 10% over 14 days)...")
    oversized = find_oversized_instances(region)
    if oversized:
        print(f"\n⚠️  Found {len(oversized)} potentially oversized instance(s):\n")
        for i in oversized:
            print(f"  {i['instance_id']:<22} {i['instance_type']:<14} CPU: {i['avg_cpu_14d']}%  ({i['name']})")
    else:
        print("  ✅ No oversized instances found.\n")

    print("\n🔍 Scanning for unattached EBS volumes...")
    volumes = find_unattached_volumes(region)
    if volumes:
        total_cost = sum(v["monthly_cost_estimate"] for v in volumes)
        print(f"\n⚠️  Found {len(volumes)} unattached volume(s) — wasting ~${total_cost:.2f}/month:\n")
        for v in volumes:
            print(f"  {v['volume_id']:<24} {v['size_gb']} GB  ${v['monthly_cost_estimate']:.2f}/mo  ({v['volume_type']})")
    else:
        print("  ✅ No unattached volumes found.\n")

    report = {"oversized_instances": oversized, "unattached_volumes": volumes,
              "generated_at": datetime.now(timezone.utc).isoformat()}
    with open("cost_report.json", "w") as f:
        json.dump(report, f, indent=2, default=str)
    print(f"\n📄 Full report saved to cost_report.json\n")


if __name__ == "__main__":
    main()
