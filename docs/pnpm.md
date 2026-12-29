# Reproduce a link that only breaks after deployment

[English README](../README.md) · [中文说明](../README.zh-CN.md) · [Lab source](../examples/pnpm_lab.py)

A developer can start an app successfully inside a monorepo while the deliverable is missing a dependency. This experiment tests that distinction with actual pnpm-created links and a fresh Node process.

## Run the experiment

Use a POSIX filesystem with native symlinks, Python 3.10+, Node, pnpm 10.33.2 and `tar` on PATH. Run from a clone. The lab creates a temporary two-package workspace, installs only a local `workspace:*` dependency in offline mode and disables install scripts. Install these tools before starting the lab.

```sh
python examples/pnpm_lab.py
```

For inspection, supply `--out lab-output` to retain a new directory. This option refuses an existing directory. If you use a preinstalled pnpm script, pass `--pnpm-cjs /path/to/pnpm.cjs`.

## What the lab checks

1. `@packlink-lab/app` calls `require('@packlink-lab/lib')`. The library exports a known string. Both packages live under `checkout/packages`.
2. The lab keeps the original app directory and creates two outputs with `pnpm --filter @packlink-lab/app --prod deploy --legacy`. The two deployments differ in [workspace hoisting](https://github.com/pnpm/pnpm.io/blob/main/versioned_docs/version-10.x/settings.md#hoistworkspacepackages).
3. It runs Node in each build directory. It checks the directory itself, a `tar -czf` archive and a ZIP made with Unix symlink metadata. The ZIP is evaluated under `--root app`.
4. It extracts only its own generated tarballs under a separate `empty-machine/` directory, then checks the actual exit status and output from `node server.js`. The checker itself never extracts archives.

The following results were observed under Ubuntu via WSL with Node 22.22.1 and pnpm 10.33.2. The script asserts these outcomes. Other pnpm releases or settings may produce different trees.

| Case | Links | Outside the selected root | Checker exit in all three formats | Node after extracting the tarball |
| --- | ---: | ---: | ---: | --- |
| `direct` | 1 | 1 | 1 | `MODULE_NOT_FOUND` |
| `hoisted` | 3 | 1 | 1 | Loaded `local-only` |
| `deployed` | 2 | 0 | 0 | Loaded `local-only` |

In `direct`, the library is a sibling package outside the app. A host-side file existence test succeeds because the working copy supplies that package. The dependency disappears when the app is moved.

In `hoisted`, a link under `node_modules/.pnpm/node_modules/@packlink-lab/app` points back to the checkout. Starting the app succeeds because this link is unused by its one import. The checker still reports it. This is why checking all links and exercising one entry point answer different questions.

In `deployed`, `hoistWorkspacePackages: false` avoids this extra workspace link in the test fixture. This setting changes dependency visibility. Evaluate it on your own workspace and consult the [pnpm 10 deployment documentation](https://github.com/pnpm/pnpm.io/blob/main/versioned_docs/version-10.x/cli/deploy.md) or the [current command reference](https://pnpm.io/cli/deploy) before changing a real deployment.

## Inspect the result yourself

```sh
python examples/pnpm_lab.py --out lab-output
python -m packlink_check lab-output/direct.tgz --require server.js
python -m packlink_check lab-output/hoisted.zip --root app
python -m packlink_check lab-output/deployed.zip --root app --require server.js
```

The first two checks intentionally exit 1. The last exits 0. Run the commands separately if your shell stops on a nonzero exit.

## Empty package in a ZIP

Keep the output of `python examples/pnpm_lab.py --out lab-output` and run these commands from the same checkout.

```sh
python -c "import shutil; shutil.make_archive('lab-output/stdlib', 'zip', root_dir='lab-output/deployed')"
python -m packlink_check lab-output/stdlib.zip --expect-links-from lab-output/deployed --require server.js
python -m packlink_check lab-output/stdlib.zip --expect-links-from lab-output/deployed --require server.js --require node_modules/@packlink-lab/lib/index.js
```

On Python 3.12 under WSL, the first check passes. The archive entry `node_modules/@packlink-lab/lib/` is a directory with no children. The original path still resolves, but an isolated Node process cannot load the package. The second check reports `missing` and exits 1. The checker cannot infer which file a runtime will load. Name that file explicitly or add a startup test.

## Find the CommonJS entry and check the unpacked app

Which file should you pass to `--require`? Ask Node in the trusted staging directory before packaging. By default, [`require.resolve`](https://nodejs.org/api/modules.html#requireresolverequest-options) follows the link into pnpm's internal `.pnpm` tree. That file can survive even if the path used by `require('@packlink-lab/lib')` breaks. Use [`--preserve-symlinks`](https://nodejs.org/api/cli.html#--preserve-symlinks) just for this lookup.

Run this POSIX shell block from the checkout with the **untouched `lab-output` you generated above**. Only extract and run your own fixture. The block uses the original `deployed.zip` and refuses an existing `lab-output/unpacked` directory. The last command intentionally fails.

```sh
(
  set -eu
  unset CDPATH NODE_OPTIONS NODE_PATH
  stage=lab-output/deployed
  archive=lab-output/deployed.zip
  out=lab-output/unpacked
  for item in lab-output "$stage" "$archive"; do
    test ! -L "$item" || exit 2
  done
  entry=$(cd "$stage" && node --preserve-symlinks -e '
    const {relative, sep} = require("node:path")
    const file = require.resolve("@packlink-lab/lib")
    const target = require("node:fs").realpathSync(file)
    if (![file, target].every(p => p.startsWith(process.cwd() + sep)))
      throw Error("Dependency outside staging")
    console.log(relative(process.cwd(), file))
  ') || exit 2
  printf 'Public entry %s\n' "$entry"
  python -m packlink_check "$archive" --root app --require server.js --require "$entry"
  mkdir "$out" || exit 2
  python -m zipfile -e "$archive" "$out"
  python -m packlink_check "$out/app" --expect-links-from "$stage" --require server.js
  result=0
  python -m packlink_check "$out/app" --expect-links-from "$stage" --require server.js --require "$entry" || result=$?
  test "$result" -eq 1
  cd "$out/app"
  node server.js
)
```

On Ubuntu via WSL with Python 3.12 and Node 22.22.1, the public entry is `node_modules/@packlink-lab/lib/index.js`.

| Step | Observed result |
| --- | --- |
| Check the ZIP with the public entry | Exit 0. The ZIP records a directory symlink. |
| Check the unpacked app with the original link names and `server.js` | Exit 0. Python's `zipfile` wrote a regular file at the link path. |
| Also require the public entry in the unpacked app | Exit 1, `not-directory` at `node_modules/@packlink-lab/lib`. |
| Start the unpacked app | Node tries to parse the link target as JavaScript and reports `SyntaxError`. |

For a real deployment, check the tree produced by your actual extractor. Use `--expect-links-from` when every original link name should survive. A packager can deliberately flatten dependencies and omit internal pnpm paths. In that case, require the public entries you ship. If resolution depends on package metadata, also require its `package.json`. ESM may select a different export, and the entry itself may have missing dependencies. Run the app with its normal runtime flags.

## 中文复现指南

请在支持原生符号链接的 Linux、macOS 或 WSL 环境下使用 Python 3.10+、Node、pnpm 10.33.2 和 `tar`。在仓库根目录运行 `python examples/pnpm_lab.py`。只使用本地工作区依赖，离线安装，并关闭安装脚本。加上 `--out lab-output` 可以保留实验目录，供上述命令检查。

脚本对三个目录逐一运行 Node，检查原始目录、TAR 和 ZIP。随后仅把实验生成的 TAR 解包到全新目录，再次启动 Node。直接打包的应用目录丢失了同级依赖，启动时报 `MODULE_NOT_FOUND`。开启工作区依赖提升的旧版部署产物含有指向源码目录的额外链接，示例应用启动时恰好没有使用它。关闭该设置后，实验中的两个链接都留在包内。更改依赖提升策略可能影响其他项目，请结合自己的 pnpm 版本和依赖关系验证。

### 找到 CommonJS 入口并检查解压结果

不知道 `--require` 该填什么文件时，在可信的待打包目录里让 Node 解析包名。默认的 `require.resolve` 会跟随链接进入 `.pnpm`，即使应用访问的包路径已经损坏，内部文件也可能还在。只在查询时加 `--preserve-symlinks`，就能得到应用使用的相对入口路径。

在仓库根目录运行[上面的完整命令](#find-the-commonjs-entry-and-check-the-unpacked-app)。请只解压和运行自己刚刚生成、未经改动的 `lab-output/deployed.zip`。命令会拒绝指向待打包目录外的入口或链接目标，已有 `lab-output/unpacked` 时也会停止。

本例解析出的入口是 `node_modules/@packlink-lab/lib/index.js`。ZIP 中的目录链接可用，但 Python 3.12 的 `zipfile` 把链接解成了同名普通文件。检查原有链接路径和 `server.js` 仍会通过。再要求包内入口时，检查器在 `node_modules/@packlink-lab/lib` 报 `not-directory` 并退出 1。最后启动 Node 会看到预期的 `SyntaxError`。

实际部署时，请检查交付工具解出的目录。若打包工具会有意移除 `.pnpm` 内部路径，可单独用 `--require` 检查公开入口。需要保留源目录所有链接名时，再加 `--expect-links-from`。依赖包元数据时也要检查 `package.json`。ESM 可能选择不同的导出，入口存在也不能保证下游依赖完整，仍需按正常参数启动验证。
