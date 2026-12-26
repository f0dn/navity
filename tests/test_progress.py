"""Progress display helpers."""

from io import StringIO

from rich.console import Console

from navity.progress import ProgressTracker, Stage, make_progress


def test_stage_without_progress_is_noop() -> None:
    stage = Stage()
    stage.set_total(5)
    stage.add_total(2)
    stage.set_detail("Song")
    stage.advance()
    stage.advance("Next")


def test_progress_tracks_three_stages() -> None:
    stream = StringIO()
    console = Console(file=stream, force_terminal=False, width=120)
    progress = make_progress(console)
    tracker = ProgressTracker(progress)
    with progress:
        resolve = tracker.stage("Resolve", 1)
        resolve.set_detail("Album")
        resolve.add_total(2)
        resolve.advance()
        resolve.advance()
        resolve.advance("Song")
        download = tracker.stage("Download", 2)
        download.advance("First")
        download.advance("Second")
        library = tracker.stage("Library", 1)
        library.advance("Song")

    tasks = progress.tasks
    assert [task.description for task in tasks] == ["Resolve", "Download", "Library"]
    assert [task.completed for task in tasks] == [3, 2, 1]
    assert [task.total for task in tasks] == [3, 2, 1]
    output = stream.getvalue()
    assert "Resolve" in output
    assert "Download" in output
    assert "Library" in output


def test_progress_escapes_markup_in_detail() -> None:
    stream = StringIO()
    console = Console(file=stream, force_terminal=False, width=120)
    progress = make_progress(console)
    tracker = ProgressTracker(progress)
    with progress:
        stage = tracker.stage("Library", 1)
        stage.set_detail("[bold]Bracket Song")
        stage.advance()
    assert "[bold]Bracket Song" in stream.getvalue()
