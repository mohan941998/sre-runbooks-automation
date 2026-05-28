# Runbook: High Error Rate

**Alert:** `AvailabilitySLOBreach` — Error rate above 0.1%
**Severity:** Critical
**Author:** Mohankumar Sekar | Senior SRE
**Last updated:** 2025

---

## 1. Acknowledge

- Acknowledge the PagerDuty alert within **5 minutes**
- Post in `#incidents`: `🔴 Investigating high error rate on [service] — owned by @mohankumar`

---

## 2. Assess blast radius (2 min)

```bash
# How many users affected?
kubectl top pods -n production

# Error rate by endpoint
kubectl logs -l app=my-app -n production --since=10m | grep "5[0-9][0-9]" | wc -l

# Check recent deploys
helm history my-app -n production
```

---

## 3. Diagnose (5 min)

### Check pods
```bash
kubectl get pods -n production
kubectl describe pod <crash-looping-pod> -n production
kubectl logs <pod> -n production --previous
```

### Check dependencies
```bash
# DB connectivity
kubectl exec -it <app-pod> -n production -- nc -zv db-service 5432

# Downstream services
kubectl exec -it <app-pod> -n production -- curl -s http://downstream-service/healthz
```

### Check Grafana
- Open: http://grafana.internal/d/sre-overview
- Look at: error rate, latency p99, pod restarts, DB connections

---

## 4. Remediation

### If caused by a bad deploy
```bash
# Rollback immediately
helm rollback my-app -n production

# Verify rollback
kubectl rollout status deployment/my-app -n production
```

### If pods are OOMKilled
```bash
# Temporarily increase memory limit
kubectl set resources deployment/my-app -n production \
  --limits=memory=1Gi --requests=memory=512Mi
```

### If DB connection exhausted
```bash
# Restart app pods to release connections
kubectl rollout restart deployment/my-app -n production
```

### If upstream dependency down
- Escalate to the owning team
- Enable circuit breaker / fallback if available

---

## 5. Communicate

Every 15 minutes post a status update in `#incidents`:

```
🔴 [15min update] — High error rate on [service]
Impact: ~X% of requests failing
Root cause: investigating / identified as [cause]
Next steps: [action]
ETA: [time]
```

---

## 6. Resolve & Post-mortem

- Resolve PagerDuty when error rate returns below 0.1% for 5+ minutes
- Post in `#incidents`: `✅ Resolved — [brief cause]. Post-mortem within 48h.`
- File post-mortem using the template in `runbooks/postmortem-template.md`

---

## Related alerts
- `LatencyP99SLOBreach` — may accompany this alert
- `PodCrashLooping` — often root cause
- `NodeHighMemory` — may trigger OOM cascades
