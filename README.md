# SoftwareGraph

SoftwareGraph records a task brief and the files that support it. A new contributor or agent can check whether the files still match the handoff before resuming work. The CLI reports changed or missing inputs and hides stale instructions.

[AL’s Terminal](https://github.com/clickbytes/AL) uses SoftwareGraph as a submodule at `tools/SoftwareGraph`. The examples below use PowerShell 7 from the AL root. For a standalone checkout, build with `dotnet build SoftwareGraph.csproj -c Release` and use the target project as `ROOT`.

## Build and test

Use .NET SDK 10. The test suite requires Python 3.10 or later on Windows x64. See the [full suite prerequisites](https://github.com/clickbytes/AL/blob/main/docs/evidence/IT-0008/sg/results.md) for additional tools. Handoff tests run without CodeGraph.

~~~powershell
rtk proxy dotnet build tools/SoftwareGraph -c Release --artifacts-path "$env:TEMP/AL-SG04B"
$cli = "$env:TEMP/AL-SG04B/bin/SoftwareGraph/release/SoftwareGraph.dll"
rtk proxy python tools/SoftwareGraph/verify_resume.py $cli
rtk proxy python tools/SoftwareGraph/verify_handoff.py $cli
rtk proxy python -X utf8 tools/SoftwareGraph/verify_snapshot.py $cli -v
rtk proxy python -X utf8 tools/SoftwareGraph/verify_recursive.py $cli -v
~~~

## Coordinate work

[Task reservations](Reservations/README.md) check the owner, revision, expiration and result hash. Their store is independent of handoff freshness. Declare which files each task will modify so that the reservation system can detect overlapping writes. Review the evidence when the work comes back.

## Prepare a handoff

Choose a separate directory under the project root for `STORE`. Keep inputs outside the store. Use the project root as the working directory. Pass manifest paths relative to that root, using forward slashes. Paths inside a manifest use forward slashes and are relative to `ROOT`. Use the original files and avoid links, empty path segments and parent traversal.

A version 1 JSON manifest has exactly five fields.

| Field | Value |
|---|---|
| `schema` | 1 for the original format, 2 for a generated snapshot |
| `iteration` | An ID such as `IT-0008`, optionally followed by one uppercase letter as in `IT-0008B` |
| `task` | A task ID such as `AL/task/R00-session` |
| `note` | Path to a UTF-8 brief of up to 256 KiB |
| `inputs` | An array of objects with a unique `path` and a `sha256` value of 64 lowercase hexadecimal digits |

The manifest must fit in 1 MiB. Hash the bytes on disk with their original line endings. For version 1, include `START.MD`, the brief, the supporting evidence and all immediate `.cs` and `.csproj` files in `spikes/AL.PtyProbe/` if that directory exists. Each author should use new filenames for the brief and manifest. Shared inputs remain live in the workspace.

## Commands

~~~text
resume ROOT MANIFEST
snapshot ROOT SPEC
preview ROOT STORE MANIFEST EXPECTED
publish ROOT STORE MANIFEST EXPECTED [MANIFEST_SHA256]
handoff ROOT STORE
handoff ROOT STORE VERSION
~~~

- `resume` compares files with one manifest. It cannot tell which author published last.
- `snapshot` generates a version 2 manifest from a scope specification. `preview` compares a candidate with its expected predecessor.
- `publish` is the only command in this group that writes to the store. Use `none` for the first publication. For later publications, use the version read **before** preparing changes. Check for `PUBLISHED` and retain the returned version. If a conflict occurs, read the new handoff and reconcile changes before trying again. Never replace the expected version automatically.
- `handoff` reads the current pointer by default. Supply a full version ID to read a specific published record. The `selection` field identifies its position in history. The `inputStatus` field reports whether the files match. Changed or missing files produce a list of differences in place of `brief`. Task acceptance is a separate decision from `CURRENT`.

| Exit code | Meaning |
|---|---|
| 0 | PUBLISHED, CURRENT or HISTORICAL with matching files |
| 1 | Invalid data, corrupt archive, disallowed path or operation failure |
| 2 | Invalid arguments |
| 3 | STALE, MISSING, NO_POINTER or NOT_PUBLISHED |
| 4 | CONFLICT with expected and actual versions, or CANDIDATE_CHANGED |

Read and publish operations return JSON on stdout. Codes 1 and 2 send diagnostics to stderr. Wrappers can change nonzero exit codes. The tests read the native process exit code directly.

## Storage and recovery

`current.json` contains `version`, `manifestSha256` and `previous`. The first record has a null predecessor. The version is the SHA-256 digest of the ASCII bytes of `SG04/1\n<manifestSha256>\n<previous or none>\n`, where each `\n` represents LF. Including the predecessor distinguishes successive publications of the same manifest.

Each `<version>.json` archive stores the same metadata and the exact manifest and brief bytes in Base64. Protect the store as carefully as the notes. Records are unsigned and unencrypted.

A writer holds an exclusive handle on `writer.lock` from the predecessor check through pointer replacement. The file may remain after the handle closes. The writer creates a temporary file in the same directory, calls `Flush(true)` and renames the file. It creates the archive without overwriting an existing one and replaces the pointer last.

Readers follow the published chain. File timestamps do not determine the current version. An interrupted writer may leave unpublished archives and `.tmp` files. Retrying the same publication verifies any existing archive before reuse. If a store with several versions loses its pointer, restore the pointer from a trusted backup.

### Guarantees and limits

The design assumes cooperating processes, stable paths on a local Windows filesystem and a build without `HANDOFF_CRASH_TEST`. A process interruption test does not simulate power loss or disk failure. Anyone controlling the store can replace the chain. Path checks cannot prevent a hostile concurrent directory swap. Pointer replacement is atomic, but reading all workspace inputs takes time. Read the handoff again if files change during review.

## Track multiple directories

`snapshot ROOT SPEC` writes a version 2 manifest to stdout without publishing it. The [AL scope example](https://github.com/clickbytes/AL/blob/main/docs/evidence/IT-0008C/handoff/interim.scope.json) includes C#, Python tests, reports and documentation. This smaller example assumes the listed files exist under `ROOT`.

~~~json
{
  "schema": 1,
  "iteration": "IT-0008C",
  "task": "AL/task/R00-session",
  "note": "notes/resume.md",
  "include": ["docs/adr/GOV03.md"],
  "watch": [
    {"folder":"spikes/AL.CombinedCommitProbe","extensions":[".cs",".csproj",".py"],"recursive":true},
    {"folder":"spikes/AL.PtyProbe","extensions":[".cs",".csproj"]}
  ]
}
~~~

The specification has its own `schema` version. In a version 2 manifest, `spec` points to that specification and `watch` repeats its scope.

- Extension matching is case insensitive. By default, each rule selects immediate files only. Set `recursive` to `true` to include new subdirectories. Both modes skip `bin` and `obj` at every level.
- At snapshot time, each watched directory must exist and contain at least one match. On resume, a deleted directory produces missing inputs. A new matching file produces `STALE` with an `added` difference.
- The tool rejects linked directories and reparse points before entering them, including during resume. It rejects files with multiple hard links when opening them. Avoid watching trees that may change during the read.
- The specification, `START.MD` and a nonempty UTF-8 brief are included automatically. The `include` array can be empty. Every input must belong to exactly one group, either an explicit entry or a watch rule.
- Overlap, empty matches, invalid paths, unknown fields and inconsistent manifests cause a data error with exit code 1. Version 2 uses the declared scope, with no default `AL.PtyProbe` selection.

### Generate and check a candidate

Read the current version before preparing changes. Keep that value if a later publication conflicts. This example uses a historical scope. Use your own up-to-date specification and brief for a new publication.

~~~powershell
$before = rtk proxy dotnet $cli handoff . docs/handoffs
if ($LASTEXITCODE) { throw 'Reconcile the current handoff first' }
$expected = ($before | ConvertFrom-Json).version
$spec = 'docs/evidence/IT-0008C/handoff/interim.scope.json'
$candidate = "candidate-$([guid]::NewGuid()).json"
$lines = rtk proxy dotnet $cli snapshot . $spec
if ($LASTEXITCODE) { throw 'Snapshot failed' }
$lines | Set-Content -LiteralPath $candidate -Encoding utf8NoBOM
rtk proxy dotnet $cli resume . $candidate
if ($LASTEXITCODE) { throw 'Candidate verification failed' }
~~~

Review `inputs` and `watch` for omitted dependencies. The `resume`, `publish` and `handoff` checks validate the specification hash, inputs and scope, including the recursive flags. A mismatch in flags, extensions or directories against the pinned specification causes a data error. Unselected extensions and files under `bin` or `obj` remain outside the scope. The author is responsible for scope completeness. The snapshot and recursive tests in the build section exercise these rules.

## Review and publish

Preview compares the candidate with the pinned predecessor. It creates neither a store nor a lock file and does not reserve a version.

~~~powershell
$review = rtk proxy dotnet $cli preview . docs/handoffs $candidate $expected
if ($LASTEXITCODE) { throw 'Preview failed' }
$preview = $review | ConvertFrom-Json
$preview.delta | ConvertTo-Json -Depth 6
~~~

Review the task, selection rules, changed paths and unchanged input count. A path in `removedFromScope` has left the evidence set and may still exist on disk. A rename appears as a removal and an addition. The `watchChanged` flag reports changes to the schema, directories or extensions, ignoring rule order. See the [sample preview](https://github.com/clickbytes/AL/blob/main/docs/evidence/IT-0008C/handoff/revision.preview.json).

After review, pin the exact candidate bytes during publication.

~~~powershell
rtk proxy dotnet $cli publish . docs/handoffs $candidate $expected $preview.manifestSha256
~~~

The shorter form `rtk proxy dotnet $cli publish . docs/handoffs $candidate $expected` omits the candidate hash check. With the hash supplied, changed manifest bytes produce exit code 4 and `CANDIDATE_CHANGED`. A changed current version produces `CONFLICT`. Repeat the review in either case. Publication also rechecks the input files.
