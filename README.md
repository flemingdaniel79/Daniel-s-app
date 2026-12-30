# Daniel-s-app

## Shared file service

`shared_file_service.py` validates completed uploads from an SMB `incoming` folder and serves accepted files through a read-only API bound exclusively to `127.0.0.1`. Approved devices use individual OS accounts and upload `.part` files before renaming them. The initial allowlist supports TXT, CSV, JSON, PDF, PNG, and JPEG files up to 20 MiB, with no overwrites or automatic deletion.

Scan once:

```bash
python3 shared_file_service.py "/path/to/shared-root" --once
```

Run the scanner and loopback-only API:

```bash
python3 shared_file_service.py "/path/to/shared-root" --port 8765
```

See [SHARED_FILES.md](SHARED_FILES.md) for the architecture, SMB permissions, device workflow, API examples, and security boundaries. The Python service does not configure SMB or NAS accounts.

## Weather reporter

`weather_reporter.py` is a dependency-free Python 3.10+ script that uses [Open-Meteo](https://open-meteo.com/) to find a city and save its current weather as validated JSON. Review Open-Meteo's usage terms; its standard API is intended for non-commercial use.

### Fetch a weather report

```bash
python3 weather_reporter.py "Berlin"
```

The script geocodes the city, requests current weather, validates the response, prints a summary, and writes `weather_report.json` in the current directory. An existing report at the output path is replaced.

Choose a different output path:

```bash
python3 weather_reporter.py "New York" --output reports/new-york-weather.json
```

Parent folders are created automatically. City names containing spaces should be quoted. Invalid cities, network errors, malformed JSON, missing fields, invalid coordinates, unexpected units, and unsupported values produce clear errors and a non-zero exit status.

### Python topics demonstrated

- HTTPS GET requests with `urllib.request` and URL-encoded query parameters
- Chaining geocoding and forecast API requests
- JSON decoding with `json` and explicit response validation
- Dataclasses, type hints, custom exceptions, and readable error messages
- Writing UTF-8 JSON reports with `pathlib`
- Testing API clients with simulated responses and `unittest.mock`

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
