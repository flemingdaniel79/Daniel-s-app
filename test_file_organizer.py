import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from file_organizer import category_for, main, organize_folder, plan_moves


class FileOrganizerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.folder = Path(self.temporary_directory.name)

    def write_file(self, relative_path: str, content: str = "content") -> Path:
        path = self.folder / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_category_for_is_case_insensitive_and_handles_unknown_files(self) -> None:
        self.assertEqual(category_for(Path("PHOTO.JPG")), "Images")
        self.assertEqual(category_for(Path("notes.txt")), "Documents")
        self.assertEqual(category_for(Path("archive.tar.gz")), "Archives")
        self.assertEqual(category_for(Path("unknown.custom")), "Other")
        self.assertEqual(category_for(Path("README")), "Other")

    def test_dry_run_plans_moves_without_creating_or_moving_anything(self) -> None:
        source = self.write_file("notes.TXT", "hello")

        report = organize_folder(self.folder)

        self.assertTrue(report.dry_run)
        self.assertTrue(source.exists())
        self.assertFalse((self.folder / "Documents").exists())
        self.assertEqual(report.moves[0]["status"], "would_move")
        self.assertEqual(
            Path(report.moves[0]["destination"]),
            self.folder / "Documents" / "notes.TXT",
        )

    def test_apply_moves_files_into_category_folders(self) -> None:
        document = self.write_file("notes.pdf", "pdf")
        image = self.write_file("photo.jpg", "image")
        unknown = self.write_file("data.custom", "custom")

        report = organize_folder(self.folder, apply_changes=True)

        self.assertFalse(document.exists())
        self.assertFalse(image.exists())
        self.assertFalse(unknown.exists())
        self.assertEqual((self.folder / "Documents" / "notes.pdf").read_text(), "pdf")
        self.assertEqual((self.folder / "Images" / "photo.jpg").read_text(), "image")
        self.assertEqual((self.folder / "Other" / "data.custom").read_text(), "custom")
        self.assertEqual(report.summary()["completed_moves"], 3)
        self.assertEqual(report.errors, [])

    def test_existing_destination_is_skipped_without_overwriting(self) -> None:
        source = self.write_file("report.pdf", "new")
        existing = self.write_file("Documents/report.pdf", "old")

        report = organize_folder(self.folder, apply_changes=True)

        self.assertEqual(source.read_text(encoding="utf-8"), "new")
        self.assertEqual(existing.read_text(encoding="utf-8"), "old")
        self.assertEqual(report.moves, [])
        self.assertEqual(report.conflicts[0]["reason"], "destination already exists")

    def test_recursive_scan_is_opt_in(self) -> None:
        nested = self.write_file("nested/song.mp3", "audio")

        top_level_report = organize_folder(self.folder, apply_changes=True)

        self.assertTrue(nested.exists())
        self.assertEqual(top_level_report.moves, [])

        recursive_report = organize_folder(
            self.folder,
            apply_changes=True,
            recursive=True,
        )

        self.assertFalse(nested.exists())
        self.assertEqual(
            (self.folder / "Audio" / "song.mp3").read_text(encoding="utf-8"),
            "audio",
        )
        self.assertEqual(recursive_report.summary()["completed_moves"], 1)

    def test_already_categorized_file_is_unchanged(self) -> None:
        image = self.write_file("Images/photo.jpg")

        report = organize_folder(self.folder, recursive=True)

        self.assertEqual(report.moves, [])
        self.assertEqual(report.unchanged, [str(image)])

    def test_recursive_plan_reserves_duplicate_destinations(self) -> None:
        self.write_file("first/report.pdf", "first")
        self.write_file("second/report.pdf", "second")

        plan = plan_moves(self.folder, recursive=True)

        self.assertEqual(len(plan.moves), 1)
        self.assertEqual(len(plan.conflicts), 1)
        self.assertEqual(
            plan.conflicts[0].reason,
            "another planned move uses this destination",
        )

    def test_category_symlink_is_not_followed(self) -> None:
        source = self.write_file("notes.pdf")
        outside_directory = tempfile.TemporaryDirectory()
        self.addCleanup(outside_directory.cleanup)
        outside = Path(outside_directory.name)
        try:
            (self.folder / "Documents").symlink_to(
                outside,
                target_is_directory=True,
            )
        except OSError as error:
            self.skipTest(f"Symlinks are unavailable: {error}")

        report = organize_folder(self.folder, apply_changes=True)

        self.assertTrue(source.exists())
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(report.conflicts[0]["reason"], "category folder is a symlink")

    def test_cli_writes_json_report(self) -> None:
        source = self.write_file("data.json", "{}")
        report_path = self.folder / "reports" / "organization.json"
        output = io.StringIO()

        with redirect_stdout(output):
            exit_code = main([str(self.folder), "--report", str(report_path)])

        self.assertEqual(exit_code, 0)
        self.assertTrue(source.exists())
        data = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["summary"]["planned_moves"], 1)
        self.assertIn("Dry run", output.getvalue())

    def test_file_path_is_rejected_as_source_folder(self) -> None:
        source = self.write_file("notes.txt")

        with self.assertRaises(NotADirectoryError):
            plan_moves(source)


if __name__ == "__main__":
    unittest.main()
