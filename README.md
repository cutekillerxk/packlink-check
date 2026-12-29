# packlink-check

[Explore the viewer](https://cutekillerxk.github.io/packlink-check/) · [简体中文](README.zh-CN.md) · [Download](https://github.com/cutekillerxk/packlink-check/releases/latest) · [Reproduce the pnpm test](docs/pnpm.md) · [CLI and JSON reference](docs/reference.md)

**Does Node start locally but fail with `MODULE_NOT_FOUND` after Docker `COPY`?** A workspace link can point outside the folder you ship. Check deployment directories, tarballs and ZIPs for broken links before release. [Reproduce a missing dependency with pnpm](docs/pnpm.md#run-the-experiment).

[Compare two actual pnpm releases](https://cutekillerxk.github.io/packlink-check/?case=pnpm). In the Linux x64 v11.0.1 tarball, four links pointed back to the build machine. In v11.1.0 the same four names resolve inside the archive. [Replay the check](docs/releases.md) without installing or running pnpm.

```text
checkout/
├── packages/lib/index.js
└── deploy/                         ← only this directory ships
    ├── server.js
    └── node_modules/@demo/lib -> ../../../packages/lib
```

The dependency resolves on the build machine. Move `deploy/` to an empty host and the target disappears. Packlink checks the paths *inside the selected artifact* and shows where the chain fails.

```text
[outside] 'node_modules/@demo/lib' (link)
  'node_modules/@demo/lib' -> '../../../packages/lib'
```

## Run it in a minute

### Download one file

1. Download [packlink-check.pyz](https://github.com/cutekillerxk/packlink-check/releases/latest/download/packlink-check.pyz) from [Releases](https://github.com/cutekillerxk/packlink-check/releases/latest). Keep it beside the artifact you want to check.
2. With Python 3.10 or newer, replace `deploy` with the directory or archive you plan to ship. Use `python3` if that is your interpreter's name.

```sh
python packlink-check.pyz deploy --require server.js
```

The checker uses only the Python standard library. It runs offline and never extracts the archive, runs package code or rewrites a link. Each release includes [SHA256SUMS](https://github.com/cutekillerxk/packlink-check/releases/latest/download/SHA256SUMS).

**No artifact handy?** From a clone, run `python examples/demo.py`. The demo builds three tiny tarballs and verifies an external link, a portable replacement and a link omitted during packaging. It also works on Windows without symlink privileges.

### Add a GitHub Actions step

After building your app, run this step on a runner with Bash and Python 3.10+ available as `python`. Replace the sample directory and entry point with your own.

```yaml
- name: Check the exact directory we ship
  uses: cutekillerxk/packlink-check@v0.2.2
  with:
    artifact: .next/standalone
    require: |
      server.js
```

The action needs no API token or write access. It fails the step on findings and input errors. Set `root` for an archive prefix or `expect-links-from` to compare with a staging tree. [Inputs, outputs and examples](docs/reference.md#github-actions).

The workflow summary lists counts and fixes. **No paths checked** means the checker found no links and you gave it no entry points. Use `require` to catch a missing file even when the packager removed every link.

### Trace several failures to one missing directory

In the [interactive example](https://cutekillerxk.github.io/packlink-check/?case=shared), five paths fail. Four stop at `vendor/shared`. The fifth needs `vendor/Logger` with a capital L. Select a path to follow its chain.

[![The viewer groups five failing paths by two stopping points](docs/viewer.png)](https://cutekillerxk.github.io/packlink-check/)

Run `python packlink-check.pyz deploy --require server.js --json > report.json` and open the report in the viewer. It reads the JSON locally, up to 8 MiB. The [offline HTML](https://github.com/cutekillerxk/packlink-check/releases/latest/download/packlink-check.html) works without a server. If the CLI omits findings, increase `--limit` to include more paths. Grouping uses the reported error code and stopping path. The viewer cannot see other failures behind a broken link.

## Common checks

| Goal | Command after downloading the zipapp |
| --- | --- |
| Check a standalone Next.js build | `python packlink-check.pyz .next/standalone --require server.js` |
| Inspect the `package/` subtree in a tarball | `python packlink-check.pyz build.tgz --root package --require dist/index.js` |
| Check a ZIP against staging | `python packlink-check.pyz deploy.zip --expect-links-from ./staging --require server.js --require node_modules/@demo/lib/index.js` |
| Extract only the `app/` subtree of a tarball | `python packlink-check.pyz bundle.tar --root app --extract-root-only` |
| Check an executable Python zipapp | `python packlink-check.pyz executable.pyz --require __main__.py` |
| Check an executable path and a directory | `python packlink-check.pyz deploy --require bin/tool --require assets/` |
| Get a machine-readable report | `python packlink-check.pyz deploy --json --limit 100` |

Exit **0** means all checked paths resolved, **1** means a path failed and **2** means the scan could not complete. A scan with no links or required paths has nothing to verify. Use `--require` for important files.

### Two packaging traps

**A directory link can turn into an empty folder.** Python's `shutil.make_archive` can preserve the name `node_modules/@demo/lib/` in a ZIP while dropping the files reached through the link. `--expect-links-from` checks names, so that path still passes. Require a known file *inside* the package as well as the server entry point. [Reproduce the empty folder](docs/pnpm.md#empty-package-in-a-zip) or [ask Node for the entry and check the unpacked app](docs/pnpm.md#find-the-commonjs-entry-and-check-the-unpacked-app).

**Selecting a directory after unpacking differs from extracting it alone.** By default `--root app` assumes the complete tar was unpacked first. If your extractor selects only `app/`, add `--extract-root-only` or set `extract-root-only: 'true'` in the action. A tar hard link that needs an earlier `cache/` member then fails with `hardlink-outside` and exit 1. The option has no effect on directories or ZIPs.

## Fix the package

- **Outside or absolute target** — copy the actual dependency under the deploy root and recreate the link relative to its containing directory. For example, ship `deploy/vendor/lib` and use `../../vendor/lib` from `deploy/node_modules/@demo/lib`.
- **Missing path** — inspect your package file list and ignore rules. Compare with the staging tree using `--expect-links-from` when the final archive contains fewer links than expected.
- **Case mismatch, cycle or non-directory** — follow the reported chain. Correct the exact spelling, replace a loop with a real target, or fix a file used as a directory.

For pnpm, inspect the output of the [deployment command](https://pnpm.io/cli/deploy) for your version. For Next.js, check the actual [standalone output](https://nextjs.org/docs/app/api-reference/config/next-config-js/output). In a monorepo, the entry point can be nested.

## Evidence from a real workspace

The [reproducible lab](docs/pnpm.md) creates an app with a local dependency using pnpm 10.33.2. It checks the directory, GNU tarball and symlink-preserving ZIP, then starts Node in a fresh directory after extracting the generated tarball.

| What ships | External links in each format | Node after unpacking |
| --- | ---: | --- |
| Workspace app directory | 1 | `MODULE_NOT_FOUND` |
| Legacy deployment with workspace hoisting | 1 | Runs |
| Legacy deployment without workspace hoisting | 0 | Runs |

The second row matters. An unused link can point outside even when the startup test passes. A clean link report also cannot prove a whole application works. Run both checks.

Examples of related upstream problems include [Next.js standalone links on Windows](https://github.com/vercel/next.js/issues/95450), [a pnpm deployment regression](https://github.com/pnpm/pnpm/issues/13754) and [symlinks omitted while packing](https://github.com/pnpm/pnpm/issues/9932). The first two are historical, closed reports.

## Scope

Packlink models a case-sensitive POSIX destination. It expands each link before the next `..` segment, stops at the deployment boundary and flags absolute paths, including Windows junctions. It reports path reachability. It cannot verify module imports, executable permissions, file contents, intended external mounts or whether a ZIP extractor preserves links.

Use a stable, trusted build output. The checker has [input limits and format restrictions](docs/reference.md#formats-and-limits) and is not an archive sandbox. Review paths before sharing logs.

## Development

```sh
python -m unittest discover -v
python -m scripts.release
python dist/packlink-check.pyz dist/packlink-check.pyz --require __main__.py
```

From a checkout, `python -m packlink_check` runs the CLI directly. `python -m pip install .` installs the `packlink-check` command. The zipapp build includes the license and produces a checksum file.

`python -m scripts.release` also produces the standalone viewer. The CLI and both builds need only Python. To run the optional browser tests with Node.js and Chrome, use `npm ci --prefix viewer --ignore-scripts` and `npm test --prefix viewer` after the build.

Codex assisted with issue research, implementation, tests and documentation. The shipped checker makes no AI calls. [MIT license](LICENSE).
