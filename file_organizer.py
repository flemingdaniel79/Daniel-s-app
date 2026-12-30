from __future__ import annotations

import argparse
import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

CATEGORY_EXTENSIONS: dict[str, frozenset[str]] = {
    "Documents": frozenset(
        {".csv", ".doc", ".docx", ".epub", ".json", ".md", ".odt", ".pdf", ".ppt", ".pptx", ".rtf", ".txt", ".xls", ".xlsx"}
    ),
    "Images": frozenset(
        {".bmp", ".gif", ".jpeg", ".jpg", ".png", ".svg", ".tif", ".tiff", ".webp"}
    ),
    "Audio": frozenset({".aac", ".flac", ".m4a", ".mp3", ".ogg", ".wav"}),
    "Video": frozenset({".avi", ".m4v", ".mkv", ".mov", ".mp4", ".mpeg", ".mpg", ".webm"}),
    "Archives": frozenset({".7z", ".bz2", ".gz", ".rar", ".tar", ".zip"}),
    "Code": frozenset(
        {".c", ".cpp", ".css", ".go", ".html", ".java", ".js", ".py", ".rb", ".rs", ".sh", ".sql", ".ts"}
    ),
}


@dataclass(frozen=True)
class Move:
    source: Path
    destination: Path
    category: str


@dataclass(frozen=True)
class Conflict:
    source: Path
    destination: Path
    reason: str


@dataclass(frozen=True)
class Plan:
    moves: tuple[Move, ...]
    conflicts: tuple[Conflict, ...]
    unchanged: tuple[Path, ...]


@dataclass
class Report:
    folder: Path
    dry_run: bool
    recursive: bool
    moves: list[dict[str, str]]
    conflicts: list[dict[str, str]]
    unchanged: list[str]
    errors: list[dict[str, str]]

    def summary(self) -> dict[str, int]:
        return {
            "planned_moves": len(self.moves),
            "completed_moves": sum(move["status"] == "moved" for move in self.moves),
            "conflicts": len(self.conflicts),
            "unchanged": len(self.unchanged),
            "errors": len(self.errors),
        }

    def to_dict(self) -> dict[str, object]:
        return {
            "folder": str(self.folder),
            "dry_run": self.dry_run,
            "recursive": self.recursive,
            "moves": self.moves,
            "conflicts": self.conflicts,
            "unchanged": self.unchanged,
            "errors": self.errors,
            "summary": self.summary(),
        }


def category_for(path: Path) -> str:
    extension = path.suffix.lower()
    for category, extensions in CATEGORY_EXTENSIONS.items():
        if extension in extensions:
            return category
    return "Other"


def iter_files(folder: Path, recursive: bool) -> list[Path]:
    candidates = folder.rglob("*") if recursive else folder.iterdir()
    return sorted(
        (path for path in candidates if path.is_file()),
        key=lambda path: str(path),
    )


def plan_moves(folder: Path, recursive: bool = False) -> Plan:
    folder = folder.expanduser().resolve()
    if not folder.exists():
        raise FileNotFoundError(f"Folder does not exist: {folder}")
    if not folder.is_dir():
        raise NotADirectoryError(f"Not a folder: {folder}")

    moves: list[Move] = []
    conflicts: list[Conflict] = []
    unchanged: list[Path] = []
    reserved_destinations: set[Path] = set()

    for source in iter_files(folder, recursive):
        category = category_for(source)
        category_folder = folder / category
        destination = category_folder / source.name

        if source == destination:
            unchanged.append(source)
            continue
        if category_folder.is_symlink():
            conflicts.append(Conflict(source, destination, "category folder is a symlink"))
            continue
        if category_folder.exists() and not category_folder.is_dir():
            conflicts.append(Conflict(source, destination, "category path is not a folder"))
            continue
        if destination in reserved_destinations:
            conflicts.append(Conflict(source, destination, "another planned move uses this destination"))
            continue
        if destination.exists() or destination.is_symlink():
            conflicts.append(Conflict(source, destination, "destination already exists"))
            continue

        reserved_destinations.add(destination)
        moves.append(Move(source, destination, category))

    return Plan(tuple(moves), tuple(conflicts), tuple(unchanged))


def organize_folder(
    folder: Path,
    apply_changes: bool = False,
    recursive: bool = False,
) -> Report:
    folder = folder.expanduser().resolve()
    plan = plan_moves(folder, recursive)
    move_results: list[dict[str, str]] = []
    conflicts = [
        {
            "source": str(conflict.source),
            "destination": str(conflict.destination),
            "reason": conflict.reason,
        }
        for conflict in plan.conflicts
    ]
    errors: list[dict[str, str]] = []

    for move in plan.moves:
        result = {
            "source": str(move.source),
            "destination": str(move.destination),
            "category": move.category,
            "status": "would_move",
        }

        if apply_changes:
            try:
                if move.destination.exists() or move.destination.is_symlink():
                    reason = "destination appeared before the move"
                    result["status"] = "conflict"
                    conflicts.append(
                        {
                            "source": str(move.source),
                            "destination": str(move.destination),
                            "reason": reason,
                        }
                    )
                else:
                    move.destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(move.source), str(move.destination))
                    result["status"] = "moved"
            except OSError as error:
                result["status"] = "error"
                result["error"] = str(error)
                errors.append(
                    {
                        "source": str(move.source),
                        "destination": str(move.destination),
                        "error": str(error),
                    }
                )

        move_results.append(result)

    return Report(
        folder=folder,
        dry_run=not apply_changes,
        recursive=recursive,
        moves=move_results,
        conflicts=conflicts,
        unchanged=[str(path) for path in plan.unchanged],
        errors=errors,
    )


def print_report(report: Report) -> None:
    mode = "Dry run" if report.dry_run else "Apply"
    print(f"{mode}: {report.folder}")

    for move in report.moves:
        status = move["status"]
        if status == "conflict":
            continue
        labels = {
            "would_move": "WOULD MOVE",
            "moved": "MOVED",
            "error": "ERROR",
        }
        label = labels.get(status, status.upper())
        detail = f" ({move['error']})" if status == "error" else ""
        print(f"{label}: {move['source']} -> {move['destination']}{detail}")

    for conflict in report.conflicts:
        print(
            f"SKIP: {conflict['source']} -> {conflict['destination']} "
            f"({conflict['reason']})"
        )

    for path in report.unchanged:
        print(f"UNCHANGED: {path}")

    summary = report.summary()
    print(
        f"Summary: {summary['planned_moves']} planned, "
        f"{summary['completed_moves']} moved, "
        f"{summary['conflicts']} conflicts, "
        f"{summary['unchanged']} unchanged, "
        f"{summary['errors']} errors."
    )


def write_report(report: Report, destination: Path) -> None:
    destination = destination.expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report.to_dict(), indent=2) + "\n",
        encoding="utf-8",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Organize files into category folders without overwriting existing files."
    )
    parser.add_argument("folder", type=Path, help="Folder containing files to organize")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Move files instead of only previewing the planned changes",
    )
    parser.add_argument(
        "--recursive",
        action="store_true",
        help="Include files in existing subfolders instead of only the top level",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="Write the full result as JSON to this path",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        report = organize_folder(
            args.folder,
            apply_changes=args.apply,
            recursive=args.recursive,
        )
        if args.report:
            write_report(report, args.report)
    except OSError as error:
        parser.exit(1, f"error: {error}\n")

    print_report(report)
    if args.report:
        print(f"Report: {args.report.expanduser().resolve()}")
    return 1 if report.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
