from tg_job_monitor.report import write_report


def test_report_sorts_filters_and_counts(store, add_job, tmp_path):
    add_job(1, text="Good match\nbody", score=7, note="fits")
    best = add_job(2, text="Best match\nbody", score=9)
    add_job(3, text="Poor match\nbody", score=3)
    add_job(4, text="Waiting\nbody")
    store.mark_notified(best)

    text = write_report(store, tmp_path / "report.md", min_score=6).read_text()

    header = "Collected: **4** · Scored: **3** · Notified: **1** · In this report: **3**"
    assert header in text
    titles = [line for line in text.splitlines() if line.startswith("## ")]
    assert titles == ["## [9/10] Best match", "## [7/10] Good match", "## [not scored] Waiting"]
    assert "- Note: fits" in text
    assert "[open](https://t.me/jobs/1)" in text


def test_empty_report(store, tmp_path):
    assert "Collected: **0**" in write_report(store, tmp_path / "r.md", min_score=6).read_text()
