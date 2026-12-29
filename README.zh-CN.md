# packlink-check

[查看示例报告](https://cutekillerxk.github.io/packlink-check/?lang=zh) · [English](README.md) · [下载](https://github.com/cutekillerxk/packlink-check/releases/latest) · [pnpm 复现实验](docs/pnpm.md) · [命令与 JSON 字段](docs/reference.md)

**构建机上能启动，Docker `COPY` 后却报 `MODULE_NOT_FOUND`？** 工作区里的链接可能指向交付目录以外的依赖。发布前先检查部署目录、TAR 或 ZIP 里的符号链接。[用 pnpm 复现缺少依赖的情况](docs/pnpm.md#run-the-experiment)。

[对照两份真实的 pnpm 发行包](https://cutekillerxk.github.io/packlink-check/?lang=zh&case=pnpm)。在 Linux x64 的 v11.0.1 压缩包里，4 条链接都指回构建机。切换到 v11.1.0，同样的 4 个名字都能找到包内目标。[复现方法](docs/releases.md#中文复现说明)无需安装或运行 pnpm。

```text
checkout/
├── packages/lib/index.js
└── deploy/                         ← 只交付这个目录
    ├── server.js
    └── node_modules/@demo/lib -> ../../../packages/lib
```

构建机能找到 `packages/lib`，但部署目录里没有这份依赖。工具只在所选范围内解析链接，指出哪一步越过了部署边界。

```text
[outside] 'node_modules/@demo/lib' (link)
  'node_modules/@demo/lib' -> '../../../packages/lib'
```

## 一分钟上手

### 下载单文件程序

1. 到 [Releases](https://github.com/cutekillerxk/packlink-check/releases/latest) 下载 [packlink-check.pyz](https://github.com/cutekillerxk/packlink-check/releases/latest/download/packlink-check.pyz)，把它放在待检查的目录或压缩包旁边。
2. 使用 Python 3.10 或更新版本，把下面的 `deploy` 换成准备交付的目录或压缩包。部分系统需要用 `python3` 启动。

```sh
python packlink-check.pyz deploy --require server.js
```

只依赖 Python 标准库。检查过程离线运行，不解压归档、不执行包内代码、不修改链接。发布页附有 [SHA256SUMS](https://github.com/cutekillerxk/packlink-check/releases/latest/download/SHA256SUMS)。

**手边没有部署包？** 克隆仓库并在项目根目录运行 `python examples/demo.py`。脚本生成三个小型压缩包，依次演示外部链接、搬迁后仍可用的链接、打包时漏掉的链接。Windows 无需创建符号链接的权限。

### 接入 GitHub Actions

在构建应用之后添加这一步，并按项目修改部署目录和入口文件。运行器需要 Bash 和可用的 `python` 命令，Python 版本至少为 3.10。

```yaml
- name: 检查即将交付的目录
  uses: cutekillerxk/packlink-check@v0.2.2
  with:
    artifact: .next/standalone
    require: |
      server.js
```

Action 无需 API 令牌或仓库写权限。检测到问题或无法完成检查时，该步骤会失败。可用 `root` 指定归档内的部署子目录，用 `expect-links-from` 对照打包前的目录。[输入、输出与用例](docs/reference.md#github-actions)。

工作流摘要会列出检查数量和修复建议。若显示 **No paths checked**，说明产物中没有链接，也没有指定待检查的路径。用 `require` 明确指定入口文件，这样即使打包器移除了所有链接，也能查出入口缺失。

## 常用命令

| 场景 | 下载单文件程序后执行 |
| --- | --- |
| 检查 Next.js 独立部署产物 | `python packlink-check.pyz .next/standalone --require server.js` |
| 只交付 TAR 里的 `package/` 子目录 | `python packlink-check.pyz build.tgz --root package --require dist/index.js` |
| 对照打包前的目录检查 ZIP | `python packlink-check.pyz deploy.zip --expect-links-from ./staging --require server.js --require node_modules/@demo/lib/index.js` |
| 只解压 TAR 里的 `app/` 子目录 | `python packlink-check.pyz bundle.tar --root app --extract-root-only` |
| 检查带解释器声明的 Python 可执行压缩包 | `python packlink-check.pyz executable.pyz --require __main__.py` |
| 检查入口和必需目录 | `python packlink-check.pyz deploy --require bin/tool --require assets/` |
| 输出 JSON 报告 | `python packlink-check.pyz deploy --json --limit 100` |

退出码 **0** 表示所有已检查路径均可解析，**1** 表示有问题，**2** 表示无法完成检查。没有链接或必需路径时，没有可验证的目标。建议用 `--require` 指明关键文件。

### 两种容易漏掉的打包问题

**目录链接可能变成同名空目录。** 用 Python 的 `shutil.make_archive` 生成 ZIP 时，可能留下 `node_modules/@demo/lib/` 这个目录名，却没有通过链接访问到的文件。`--expect-links-from` 只检查路径是否可达，因此仍会通过。除了服务入口，还要用 `--require` 指定依赖包内的关键文件。可以[用 pnpm 复现空目录问题](docs/pnpm.md#empty-package-in-a-zip)，也可以[让 Node 找到包入口并检查解压结果](docs/pnpm.md#找到-commonjs-入口并检查解压结果)。

**完整解包后选择目录和只解压该目录，结果可能不同。** 默认的 `--root app` 假设先完整解包。如果只提取 `app/`，请加上 `--extract-root-only`，或在 Action 中设置 `extract-root-only: 'true'`。若 TAR 内的硬链接需要先解压 `cache/` 下的文件，此时会报告 `hardlink-outside` 并返回退出码 1。该选项不改变普通目录和 ZIP 的检查结果。

## 如何修复

- **越界或绝对路径**　把实际依赖打包进交付目录，按链接所在目录重建相对链接。例如，把依赖放到 `deploy/vendor/lib`，让 `deploy/node_modules/@demo/lib` 指向 `../../vendor/lib`。
- **路径缺失**　检查包文件清单和忽略规则。如果打包后链接数量变少，用 `--expect-links-from` 对照打包前的目录。
- **大小写不符、循环或中间路径不是目录**　沿报告中的链路逐项核对大小写，把环路中的链接替换为真实目标，或者修正被当成目录的文件。

pnpm 项目应检查对应版本的 [deploy 命令](https://pnpm.io/cli/deploy) 实际输出。Next.js 项目应检查 [standalone 目录](https://nextjs.org/docs/app/api-reference/config/next-config-js/output)，多包仓库的入口可能位于更深层的子目录中。

## 真实 pnpm 工作区实验

[复现脚本](docs/pnpm.md) 用 pnpm 10.33.2 创建一个依赖本地库的应用，分别检查目录、GNU TAR 压缩包和保留符号链接的 ZIP，再把刚生成的 TAR 解压到全新目录中启动 Node。

| 交付方式 | 三种格式各自的外链数量 | 解包后启动 Node |
| --- | ---: | --- |
| 直接打包工作区应用目录 | 1 | `MODULE_NOT_FOUND` |
| 旧版部署流程，启用工作区依赖提升 | 1 | 成功 |
| 旧版部署流程，关闭工作区依赖提升 | 0 | 成功 |

第二行说明，程序启动时未访问的链接也可能越界。反过来，链接都能解析也无法证明应用一定可用。实际发布时建议同时检查链接并运行启动测试。

相关案例包括 [Windows 上的 Next.js standalone 链接](https://github.com/vercel/next.js/issues/95450)、[pnpm deploy 回归](https://github.com/pnpm/pnpm/issues/13754) 和 [打包漏掉符号链接](https://github.com/pnpm/pnpm/issues/9932)。前两个问题已在上游关闭，可作为历史回归样例。

## 适用范围

工具模拟大小写敏感的 POSIX 目标环境，先展开符号链接，再处理后面的 `..`。遇到部署边界立即停止，绝对路径和 Windows 目录联接也会被标记。结果仅说明路径能否解析，无法验证模块导入、执行权限、文件内容、计划中的外部挂载或特定 ZIP 解压器是否保留链接。

请检查内容稳定、来源可信的构建产物。工具有[格式与资源限制](docs/reference.md#formats-and-limits)，不能作为不可信归档的安全沙箱。分享日志前请检查路径中是否含有敏感信息。

## 找出多条路径的共同断点

[示例报告](https://cutekillerxk.github.io/packlink-check/?lang=zh)中，5 条路径里有 4 条停在了同一个缺失目录 `vendor/shared`。另一条指向 `vendor/logger`，实际包中是大写的 `vendor/Logger`。选中受影响的路径，就能逐步查看链接指向。

执行 `python packlink-check.pyz deploy --require server.js --json > report.json`，然后用浏览器打开查看器，选择这份 JSON。单份报告最大 8 MiB，仅在本地读取。也可下载[离线 HTML](https://github.com/cutekillerxk/packlink-check/releases/latest/download/packlink-check.html)断网使用。若报告省略了部分条目，可增加 `--limit` 后重新生成。归组依据是错误代码和出错位置，修复后应再跑一次检查。

## 本地开发

```sh
python -m unittest discover -v
python -m scripts.release
python dist/packlink-check.pyz dist/packlink-check.pyz --require __main__.py
```

克隆后可直接用 `python -m packlink_check` 执行。运行 `python -m pip install .` 可安装 `packlink-check` 命令。构建脚本会生成含许可证的单文件程序和校验文件。

运行 `python -m scripts.release` 还会生成离线查看器。使用和构建工具都只需 Python。若要执行浏览器测试，安装 Node.js 和 Chrome，构建后运行 `npm ci --prefix viewer --ignore-scripts` 和 `npm test --prefix viewer`。

项目使用 Codex 辅助需求调研、实现、测试与文档编写。检查程序运行时不调用任何 AI 服务。[MIT 许可证](LICENSE)。
