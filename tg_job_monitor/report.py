"""Step 4: write the Markdown report."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .db import JobStore


def write_report(store: JobStore, path: Path, min_score: int) -> Path:
    counts = store.counts()
    jobs = store.for_report(min_score)
    lines = [
        f"# Job report, {datetime.now():%Y-%m-%d %H:%M}",
        "",
        f"Collected: **{counts.collected}** · Scored: **{counts.scored}** · "
        f"Notified: **{counts.notified}** · In this report: **{len(jobs)}**",
        "",
    ]
    for job in jobs:
        score = f"{job.score}/10" if job.score is not None else "not scored"
        lines.append(f"## [{score}] {job.headline}")
        lines.append(f"- Channel: `{job.channel}` · {job.posted_at[:16]} · [open]({job.url})")
        if job.score_note:
            lines.append(f"- Note: {job.score_note}")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
