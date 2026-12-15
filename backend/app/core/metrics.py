"""Prometheus metrics shared by api and workers."""

from prometheus_client import Counter, Gauge, Histogram

REQUEST_LATENCY = Histogram(
    "clipzh_http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route", "status"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
JOB_DURATION = Histogram(
    "clipzh_job_duration_seconds",
    "Background job duration by stage",
    ["stage"],
    buckets=(0.1, 0.5, 1, 5, 15, 30, 60, 120, 300, 600, 1200),
)
JOB_FAILURES = Counter("clipzh_job_failures_total", "Failed jobs by stage", ["stage"])
JOBS_COMPLETED = Counter("clipzh_jobs_completed_total", "Completed clip jobs")
QUEUE_DEPTH = Gauge("clipzh_queue_depth", "Jobs waiting in the arq queue")
