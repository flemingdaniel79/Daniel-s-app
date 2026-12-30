# Shared file service

`shared_file_service.py` provides two dependency-free Python 3.10+ components:

1. A host-side validator that processes completed uploads from `incoming` into `accepted` or `rejected`.
2. A read-only HTTP API bound exclusively to `127.0.0.1` for trusted applications on the host.

The service does not configure SMB, create accounts, or administer a NAS. Those steps remain under the host administrator's control.

## Architecture

```text
Approved LAN devices
        | SMB with individual accounts
        v
incoming/  -- .part upload, then rename to final name
        |
        v
Host validator and scanner
        |                     |
        v                     v
accepted/                  rejected/
        |
        v
Loopback-only read API <- Trusted applications on the host
```

The API cannot upload, delete, or list files. It reads accepted files by relative path and returns their content, content type, and SHA-256 hash.

## Directory and permission model

| Directory | Approved devices | Host service | Local API |
| --- | --- | --- | --- |
| `incoming` | Create, write, and rename their own uploads | Read and move files | No access |
| `accepted` | No access | Write validated files | Read only |
| `rejected` | No access | Write rejected files | No access |

Exact upload-only ACL behavior varies between Windows, Samba, and NAS systems. Renaming a `.part` file can require permission to rename or replace that temporary file. Test the permissions with a non-administrator account before deployment. Devices must not receive administrator or host-service credentials.

Use individual accounts rather than one shared password. Firewall rules and device allowlists can supplement accounts, but IP addresses and device names are not strong identities on their own.

## Host and SMB setup

1. Create the service root and its `incoming`, `accepted`, and `rejected` directories on the host or NAS.
2. Create a dedicated host-service account with access to all three directories and a separate account for each approved device or user.
3. Share only `incoming` with approved devices. Do not share `accepted` or `rejected`.
4. Grant devices permission to create and write their own temporary files and rename them after upload. Do not grant permission to read other users' files or delete existing content.
5. Restrict SMB access to the trusted LAN with host or network firewall rules. Do not configure port forwarding, public ingress, or internet access.
6. Use a current SMB version and enable SMB encryption where the host and clients support it.
7. Configure backups and retention separately. The service never automatically deletes files.

The Python service can create the three directories when it starts, but the administrator must apply the actual sharing and permission settings.

## Device upload workflow

1. Upload the file as `filename.ext.part`.
2. Confirm that the upload completed successfully.
3. Rename it to `filename.ext` in the same directory.
4. Do not reuse the name of an existing accepted file. Duplicate names are rejected without overwriting the original.

Nested folders are supported. Symbolic links and directory symlinks are not followed or accepted.

## Validation rules

The initial allowlist is:

| Extension | Validation |
| --- | --- |
| `.txt` | Non-empty UTF-8 text |
| `.csv` | Non-empty UTF-8 CSV that can be parsed |
| `.json` | UTF-8 JSON that can be parsed |
| `.pdf` | PDF header signature |
| `.png` | PNG header signature |
| `.jpg`, `.jpeg` | JPEG header signature |

The maximum file size is **20 MiB**. Empty files, unsupported extensions, invalid content, oversize files, and symbolic links are rejected. Header checks are not a substitute for antivirus or malware scanning; add appropriate host security scanning for untrusted files.

Rejected files are moved to `rejected`. If a rejected name already exists, a numeric suffix is added so neither rejection is overwritten. Scanner output includes the status, reason, size, SHA-256 hash when available, and destination.

## Run the validator once

```bash
python3 shared_file_service.py "/path/to/shared-root" --once
```

Each processed file produces one JSON result on standard output. This mode does not start the API.

## Run the scanner and local API

```bash
python3 shared_file_service.py "/path/to/shared-root" --port 8765
```

The scanner runs every two seconds by default. Change the interval if needed:

```bash
python3 shared_file_service.py "/path/to/shared-root" --scan-interval 5
```

The HTTP listener has no configurable bind address and always uses `127.0.0.1`. It is not reachable from other devices.

Read an accepted file from a trusted host application:

```bash
curl --fail "http://127.0.0.1:8765/files/example.json" --output example.json
```

For nested files, use the relative path:

```bash
curl --fail "http://127.0.0.1:8765/files/nested/example.json" --output example.json
```

The health endpoint is available at `/health`. `POST`, `PUT`, and `DELETE` return HTTP 405. Invalid paths return HTTP 400, missing files return HTTP 404, and successful responses include `X-Content-SHA256` and `X-Content-Type-Options: nosniff`.

## Security boundaries

- Keep the SMB share on a trusted LAN and do not expose it to the internet.
- Keep the API on loopback. Remote devices must use SMB, not this API.
- Run the host service under a dedicated least-privilege OS account.
- Treat applications on the host as trusted. Loopback alone does not distinguish between local users or processes; add local authentication if that trust assumption is inappropriate.
- Validate files before processing them and use separate malware scanning where required.
- Protect rejected files because they can contain untrusted or sensitive content.

## Run the tests

```bash
python3 -m unittest -v
```

The tests use temporary directories and ephemeral loopback ports. They do not configure SMB or require external network access.
