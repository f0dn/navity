"""Rich progress reporting for the three pipeline stages."""

from rich.console import Console
from rich.markup import escape
from rich.progress import BarColumn, Progress, TaskProgressColumn, TextColumn
from rich.table import Column


class Stage:
    """A single stage bar; safe no-op when progress reporting is disabled."""

    def __init__(self, progress: Progress | None = None, task_id=None) -> None:
        self._progress = progress
        self._task_id = task_id

    def set_total(self, total: int) -> None:
        if self._progress is not None and self._task_id is not None:
            self._progress.update(self._task_id, total=total)

    def add_total(self, amount: int) -> None:
        if self._progress is None or self._task_id is None:
            return
        task = self._progress.tasks[self._task_id]
        total = (task.total or 0) + amount
        self._progress.update(self._task_id, total=total)

    def set_detail(self, detail: str) -> None:
        if self._progress is not None and self._task_id is not None:
            self._progress.update(self._task_id, detail=escape(detail))

    def advance(self, detail: str | None = None) -> None:
        if self._progress is None or self._task_id is None:
            return
        updates = {"advance": 1}
        if detail is not None:
            updates["detail"] = escape(detail)
        self._progress.update(self._task_id, **updates)


class ProgressTracker:
    """Creates named stage bars on a Rich :class:`Progress` instance."""

    def __init__(self, progress: Progress | None = None) -> None:
        self.progress = progress

    def stage(self, name: str, total: int = 0) -> Stage:
        if self.progress is None:
            return Stage()
        task_id = self.progress.add_task(name, total=total, detail="")
        return Stage(self.progress, task_id)


def make_progress(console: Console | None = None) -> Progress:
    """Build the Rich progress display used by the CLI."""
    return Progress(
        TextColumn("[bold cyan]{task.description:<10}"),
        BarColumn(bar_width=30),
        TaskProgressColumn(),
        TextColumn("{task.completed:>4}/{task.total:<4}"),
        TextColumn(
            "[dim]{task.fields[detail]}[/dim]",
            table_column=Column(overflow="ellipsis", ratio=1),
        ),
        console=console,
        transient=False,
    )
