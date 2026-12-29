# packlink-check

[简体中文](README.zh-CN.md) · [Download](https://github.com/cutekillerxk/packlink-check/releases/latest) · [Reproduce the pnpm test](docs/pnpm.md) · [CLI and JSON reference](docs/reference.md)

**Will this package still work when the checkout disappears?** Check a deployment directory, tarball or ZIP for broken links before the Docker copy, artifact upload or release.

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
  uses: cutekillerxk/packlink-check@v0.1.0
  with:
    artifact: .next/standalone
    require: |
      server.js
```

The action needs no API token or write access. It fails the step on findings and input errors. Set `root` for an archive prefix or `expect-links-from` to compare with a staging tree. [Inputs, outputs and examples](docs/reference.md#github-actions).

## Common checks

| Goal | Command after downloading the zipapp |
| --- | --- |
| Check a standalone Next.js build | `python packlink-check.pyz .next/standalone --require server.js` |
| Inspect the `package/` subtree in a tarball | `python packlink-check.pyz build.tgz --root package --require dist/index.js` |
| Find links dropped by an archiver | `python packlink-check.pyz deploy.zip --expect-links-from ./staging` |
| Check an executable path and a directory | `python packlink-check.pyz deploy --require bin/tool --require assets/` |
| Get a machine-readable report | `python packlink-check.pyz deploy --json --limit 100` |

Exit **0** means all checked paths resolved, **1** means a path failed and **2** means the scan could not complete. A scan with no links or required paths has nothing to verify. Use `--require` for important files.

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
python scripts/build.py
python dist/packlink-check.pyz dist/packlink-check.pyz --require __main__.py
```

From a checkout, `python -m packlink_check` runs the CLI directly. `python -m pip install .` installs the `packlink-check` command. The zipapp build includes the license and produces a checksum file.

Codex assisted with issue research, implementation, tests and documentation. The shipped checker makes no AI calls. [MIT license](LICENSE).
