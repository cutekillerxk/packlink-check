# Catch a broken link in a published pnpm tarball

[View the four failures](https://cutekillerxk.github.io/packlink-check/?case=pnpm) · [See the fixed targets](https://cutekillerxk.github.io/packlink-check/?case=pnpm-fixed) · [中文对照](https://cutekillerxk.github.io/packlink-check/?lang=zh&case=pnpm)

A [pnpm user reported](https://github.com/pnpm/pnpm/issues/11398) that a strict installer refused a published archive. Normal startup could miss the problem because it did not need to follow the affected links. The [upstream fix](https://github.com/pnpm/pnpm/pull/11399) preserved relative symlinks when copying files into the distribution.

We checked the original `pnpm-linux-x64.tar.gz` assets from two historical releases. The check reads the archive without extraction or execution. This is a regression example, independent of the pnpm project.

| Asset | Bytes | Indexed entries | Symlinks | Absolute targets | CLI exit |
| --- | ---: | ---: | ---: | ---: | ---: |
| [v11.0.1](https://github.com/pnpm/pnpm/releases/tag/v11.0.1) · [Saved JSON](../viewer/pnpm-11.0.1.json) | 46,687,134 | 778 | 4 | 4 | 1 |
| [v11.1.0](https://github.com/pnpm/pnpm/releases/tag/v11.1.0) · [Saved JSON](../viewer/pnpm-11.1.0.json) | 50,532,830 | 546 | 4 | 0 | 0 |

Both archives have the same four link names in `dist/node_modules/.bin/`. The first report hides absolute targets as `<absolute>`. A separate pass over the tar headers found that all four [new relative targets](../viewer/pnpm-targets.json) point directly to regular files stored in the second archive.

| Link | Target in v11.1.0 |
| --- | --- |
| `node-gyp` | `../node-gyp/bin/node-gyp.js` |
| `node-which` | `../which/bin/which.js` |
| `nopt` | `../nopt/bin/nopt.js` |
| `semver` | `../semver/bin/semver.js` |

These two snapshots establish the change for Linux x64. They do not identify the first fixed release, test other architectures or prove that pnpm runs correctly. The [separate workspace experiment](pnpm.md) pairs path checks with a real Node startup.

## Reproduce from a checkout

Download both original archives into an empty scratch directory. The following commands use curl and Python 3.10+ in a Unix shell at the repository root. The two downloads total about 93 MiB. The browser demo uses only the saved reports and the short list of relative targets.

```sh
work=$(mktemp -d)
curl -fLsS -o "$work/old.tar.gz" https://github.com/pnpm/pnpm/releases/download/v11.0.1/pnpm-linux-x64.tar.gz
curl -fLsS -o "$work/new.tar.gz" https://github.com/pnpm/pnpm/releases/download/v11.1.0/pnpm-linux-x64.tar.gz
python examples/check_pnpm_releases.py "$work/old.tar.gz" "$work/new.tar.gz"
```

The [verification script](../examples/check_pnpm_releases.py) checks the two asset digests before running the project CLI. It compares the JSON objects with the viewer reports and checks the old names against the new package. A second check uses Python's `tarfile` headers to verify the link names, their types and their exact targets. That simple one-hop check is specific to this pair of archives. For your own package, run the normal CLI.

```sh
# Expect exit 1 on the first command, then 0 on each of the other two.
python -m packlink_check "$work/old.tar.gz"
python -m packlink_check "$work/new.tar.gz"
python -m packlink_check "$work/new.tar.gz" --expect-links-from "$work/old.tar.gz"
```

`--expect-links-from` checks that source link paths still resolve in the destination. A packager may legitimately materialize a directory or a file at the same path. Use [`--require` on application entry points](pnpm.md#find-the-commonjs-entry-and-check-the-unpacked-app) and run a startup check after unpacking.

### Release digests

The SHA-256 values match the GitHub asset metadata for [v11.0.1](https://api.github.com/repos/pnpm/pnpm/releases/tags/v11.0.1) and [v11.1.0](https://api.github.com/repos/pnpm/pnpm/releases/tags/v11.1.0).

```text
8094c4cea89440c2a4208f5a6402de7b3802bb39c480c1d854519b0545c1554d  old.tar.gz
f8da71d8f9440b31d3a62edb2d910e7c4148b32767d8f203a514db82ea7dbe5f  new.tar.gz
```

## 中文复现说明

[打开真实发行包对照](https://cutekillerxk.github.io/packlink-check/?lang=zh&case=pnpm)。pnpm 的历史版本曾出现链接指回构建机的情况，普通启动流程未必会访问这几条路径，部分安装工具却会拒绝解包。检查 v11.0.1 的 Linux x64 发行包，4 个符号链接都指向绝对路径。切换到 v11.1.0，原来的 4 个名字都在，目标改为包内的相对路径。

复现脚本会先核对两份文件的 SHA-256，再分别检查 CLI 报告和原始 TAR 目录，不解压也不运行 pnpm。演示页只含检查结果，离线也能查看。这里验证的是两个历史发行包的链接是否可移植。应用能否真正运行还需要独立的启动测试。
