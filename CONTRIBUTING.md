# Contributing

Start with the smallest tree that exhibits the behavior. Include the literal text of each symlink target, the deployment root and what happened after copying the directory or unpacking the archive in a fresh location. Please remove private names, credentials and unrelated files from examples.

## Local checks

Python 3.10+ is sufficient for the standard suite.

```sh
python -m unittest discover -v
python examples/demo.py
python scripts/build.py
python dist/packlink-check.pyz dist/packlink-check.pyz --require __main__.py
```

A platform-specific test can skip when the filesystem lacks native symlinks, junctions or FIFOs. The Linux tests compare the resolver with actual `stat` results inside a controlled tree. The optional [pnpm experiment](docs/pnpm.md) also starts Node in a relocated deployment.

For code style, use `ruff check packlink_check tests scripts examples` and `ruff format --check packlink_check tests scripts examples`. Ruff is a development tool only.

## What to test when contributing

- A new reader should produce the same link decisions as the equivalent directory. Cover ambiguous archive names, special entries and input limits. Keep extraction out of the checker.
- A resolver change should include both a failing example and a nearby valid case. For a change involving `..`, verify how the operating system resolves the path after symlink expansion.
- A new finding should include a corrective action, a text and JSON example, and an exit-code test.
- Keep the deployed CLI and zipapp independent of network services. If an example needs another tool, list its version and keep it optional.
