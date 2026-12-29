# CLI and report reference

[README](../README.md) · [中文说明](../README.zh-CN.md)

## Invocation

Run `python packlink-check.pyz ARTIFACT` with the downloaded file, `python -m packlink_check ARTIFACT` from a checkout, or `packlink-check ARTIFACT` after installing the package.

| Argument | Meaning |
| --- | --- |
| `ARTIFACT` | Directory, ZIP, tar, gzip tar or bzip2 tar. Detection uses file bytes. |
| `--root DIR` | Deploy this directory after a full unpack. The default is the entire tree. |
| `--extract-root-only` | Model tar hard links when extracting only the selected subtree. Has no effect on directories or ZIPs. |
| `--require PATH` | Also resolve this file or directory. End the path with `/` or `/.` to require a directory. Repeat for more paths. |
| `--expect-links-from SOURCE` | Require every original symbolic link path in SOURCE to resolve in the selected artifact. |
| `--json` | Emit one JSON object on stdout. |
| `--limit N` | Retain the first N findings in path order. The default is 20. Counts cover all checked paths. |
| `--max-entries N` | Reject more than N input entries or indexed paths, including implicit directories. Default 250,000 per input. |
| `--max-tar-mib N` | Cap each tar scan by uncompressed offset. Default 8,192 MiB. |
| `--version` | Print the program version and exit. |

Use forward slashes for paths *inside* the artifact. Root and required paths must be relative and cannot contain `..`. Use `--` before an artifact starting with a dash. Repeated checks on the same canonical path produce one result. A directory requirement takes precedence over a plain path requirement.

### Link resolution

Each destination is a virtual, case-sensitive POSIX tree. Relative symbolic links start at the containing directory. In `a/link/../file` the target of `link` is expanded before `..`. Repeated links that resolve back to a directory can be valid. A link encountered recursively while its own target is being expanded is a cycle.

The selected root moves as a unit. An absolute target is flagged even if the destination could be mounted at that exact path. Likewise, leaving the root and re-entering it is outside this model. Names that differ only in case are never silently equated. An unambiguous, case-folded match is offered as a spelling hint.

### Compare two stages

Some packagers omit links entirely. After that, there is no broken link to discover by inspecting the final package alone.

```sh
python packlink-check.pyz release.tgz --root app --expect-links-from staging --require server.js
```

The entire source tree supplies the link paths. `--root` applies only to the destination. A link replaced by a reachable regular file or directory passes. Target identity and file contents are not compared. Ordinary source files that were never links must be named with `--require` if they matter. For a [directory link stored as an empty ZIP directory](pnpm.md#empty-package-in-a-zip), also name a file such as `--require node_modules/@demo/lib/index.js`.

### Full versus selective tar extraction

Tar hard links name earlier members relative to the **archive root**. Suppose `app/node_modules/lib/index.js` is a hard link to `cache/index.js` written earlier in the same tar.

```sh
python packlink-check.pyz bundle.tar --root app --require node_modules/lib/index.js
python packlink-check.pyz bundle.tar --root app --extract-root-only --require node_modules/lib/index.js
```

The first command models unpacking the entire tar before copying `app/`. The file already exists under both names and the check passes. The second command models selecting only `app/` during extraction. The required earlier member is unavailable, so the check reports `hardlink-outside` and exits 1. A later hard link or symlink depending on that member also fails. To fix this, unpack fully before copying or package `app/` separately with its own file data.

Every selected hard link is checked in selective mode, even without `--require`. Choosing the entire archive keeps every target available. The same structural checks apply to the complete input in either mode. A forward reference, absent member or non-file hard-link target is an input error and exits 2. The checker does not attempt to reproduce extractor-specific recovery behavior.

## Exit codes and JSON

| Code | Status | Meaning |
| ---: | --- | --- |
| 0 | `ok` | All requested paths resolve. If `checked` is zero, the scan made no path assertions. |
| 1 | `issues` | At least one path failed. |
| 2 | `error` | Invalid input, unreadable data, unsupported format or limit exceeded. |

With `--json`, completed reports have `schema: 1`. For a reproducible example, run `python examples/demo.py --out samples` from a clone, then `python -m packlink_check samples/outside.tgz --require server.js --json`.

```json
{
  "schema": 1,
  "status": "issues",
  "input": "tar.gz",
  "entries": 7,
  "links": 1,
  "required": 1,
  "source_links": 0,
  "checked": 2,
  "issues": 1,
  "by_code": {"outside": 1},
  "omitted": 0,
  "findings": [
    {
      "code": "outside",
      "path": "node_modules/@demo/lib",
      "at": "node_modules/@demo/lib",
      "chain": [
        {"path": "node_modules/@demo/lib", "target": "../../../packages/lib"}
      ],
      "suggestion": null,
      "checks": ["link"],
      "fix": "Include the target inside the artifact, then relink to that internal copy."
    }
  ]
}
```

`entries` includes implicit directories and excludes the root. `checked` counts the union of links, additional required paths and source link names. `issues` counts failing paths, even when several share a root cause. `omitted` counts findings hidden by `--limit`. A chain is ordered from the first link encountered to the failing step. Absolute targets are shown as `<absolute>`. Relative paths, file names and OS error messages can disclose local details.

`links` always counts symbolic links. If selective extraction checks tar hard links, `tar_hard_links` counts them and `checked` includes those paths once. Their role in `checks` is `tar-hard-link`. For `hardlink-outside`, `path` is relative to the selected root and `at` identifies the required member relative to the entire archive. `chain` records any symbolic link expansions before reaching the blocked hard link.

A scan error yields `{"schema": 1, "status": "error", "error": "..."}`. Invalid command syntax such as an unknown option is handled by argparse, which writes usage to stderr and exits 2.

| Finding | Reason |
| --- | --- |
| `outside` | A target leaves the selected deployment root. |
| `hardlink-outside` | A selected tar hard link depends on a member excluded by `--extract-root-only`. |
| `absolute` | A target is absolute, UNC or drive-qualified. |
| `backslash` | An archive or POSIX link contains an ambiguous backslash separator. |
| `missing` | A component does not exist in the virtual tree. |
| `case-mismatch` | An exact match failed but a unique case-folded spelling exists. |
| `cycle` | The same symlink was re-entered during expansion. |
| `not-directory` | The path attempts to traverse a regular file. |
| `hop-limit` | More than 40 symbolic link expansions were required. |
| `path-limit` | The expanded name exceeds the path or nesting limit. |

## GitHub Actions

Place the check after producing the artifact. The runner needs Bash and Python 3.10+ on PATH as `python`. No token is passed to the checker. For stronger version pinning, replace the release tag with the corresponding full commit SHA.

```yaml
- name: Check archived deployment
  id: deployment
  uses: cutekillerxk/packlink-check@v0.2.1
  with:
    artifact: release.tgz
    root: app
    expect-links-from: staging
    require: |
      server.js
      assets/
```

Only `artifact` is required. `require` takes one path per line, trimming surrounding whitespace and skipping blank lines. The action exports `status`, `links` and `issues`. On a scan error, only `status` is available. A nonzero checker exit fails the step. The repository [CI](../.github/workflows/test.yml) exercises the local action alongside the CLI.

When the deploy step extracts just the selected tar subtree, set `extract-root-only: 'true'` beside `root: app`. The default is `'false'`. Invalid boolean values exit 2. For a directory link, add a known nested file to `require` as well.

The Actions job summary shows how many paths were checked and gives a fix for each category of failure. If the scan made no assertions, it explicitly says **No paths checked**. Filenames, targets and error details stay in the step log. Check its visibility before using private artifacts in a public workflow.

## Formats and limits

- A filesystem scan enumerates child entries, recognizes native symlinks and Windows junctions, and reads link metadata. It does not intentionally follow child links. The supplied input path itself is resolved by the operating system. Use a stable directory, with no concurrent writers. Unsupported reparse points and special files cause an input error.
- ZIP inspection uses Python's central directory reader, including ZIP64 support. A ZIP signature can appear at byte zero or immediately after one `#!` interpreter line of up to 4,096 bytes including its newline. This supports executable Python zipapps without running them. A single metadata read is capped at 64 MiB. Python reads the directory before the entry limit is checked. Ordinary file bodies are skipped. Unix-style symlink entries must have stored or deflated, unencrypted UTF-8 targets of at most 4,096 bytes and at most 64 KiB compressed. A ZIP that encoded a link as text looks like a regular file.
- Plain, gzip and bzip2 tar streams are supported. Compressed streams must be decompressed to reach subsequent headers. Extended metadata blocks are capped at 1 MiB. A tar hard link must reference a previous regular member from the archive root. It becomes a file in the virtual tree. Sparse entries, forward hard links, xz and zstd are unsupported.
- Entry names and targets are limited to 4,096 characters and 256 components. Indexed names and targets together are limited to 64 Mi characters per tree. Conflicting entries, root escapes in member names and entries nested under links are rejected. Repeated identical directory declarations are allowed.
- The limits bound specific work and do not guarantee a maximum memory or CPU footprint. Inspect trusted build outputs in a controlled environment. This is a path check only. It does not certify payload integrity, verify every compressed stream or emulate a particular extractor.
