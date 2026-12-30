# Daniel-s-app

## File organizer

`file_organizer.py` is a dependency-free Python script that organizes a mixed folder into `Documents`, `Images`, `Audio`, `Video`, `Archives`, `Code`, and `Other` subfolders. It uses Python 3.10 or newer.

### Preview a folder

```bash
python3 file_organizer.py "/path/to/folder"
```

The default is a dry run. It prints the planned moves without creating folders or changing files.

### Apply the changes

```bash
python3 file_organizer.py "/path/to/folder" --apply
```

Existing files are never intentionally overwritten. If a destination name is already used, the incoming file stays where it is and the conflict is reported. Category folders that are symlinks are also skipped.

Only files at the top level are processed by default. To include existing subfolders:

```bash
python3 file_organizer.py "/path/to/folder" --apply --recursive
```

Recursive mode can move files out of existing subfolders. Preview with `--recursive` before combining it with `--apply`.

### Save a JSON report

```bash
python3 file_organizer.py "/path/to/folder" --report organization-report.json
```

The report includes planned or completed moves, conflicts, unchanged files, errors, and summary counts. `--report` can be used with or without `--apply`.

### Customize categories

Edit `CATEGORY_EXTENSIONS` in `file_organizer.py` to add extensions or change category names. Matching is case-insensitive, and files without a recognized extension go to `Other`.

### Python topics demonstrated

- `pathlib.Path` for portable path construction, inspection, and file operations
- `Path.iterdir()` for top-level scanning and `Path.rglob()` for recursive scanning
- Functions, data classes, type hints, and immutable move plans
- Safe file moves with destination checks and actionable conflict reports
- Command-line arguments with `argparse` and JSON output with `json`
- Standard-library testing with `unittest` and temporary directories

### Run the tests

```bash
python3 -m unittest -v
```
