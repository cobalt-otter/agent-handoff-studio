# Platform checks · 平台与启动验证

| Host | Supported entry points | Evidence |
| --- | --- | --- |
| macOS | Source, portable Python app, optional Finder launcher and loopback UI | Tested locally on arm64. The launcher is unsigned. |
| Linux | Source, portable Python app and loopback UI on local POSIX filesystems with the required guards | Reproducible commands below. No native Linux result is claimed. |
| Native Windows | Read the offline HTML and Markdown guides, inspect the example, run Python with `--help` or `--version` | Operations including default startup, `serve`, `demo`, scans, exports and verification return 2 before dispatch. The refusal is tested by simulation. |
| WSL, network shares and compatibility layers | Outside the validated configurations | Do not infer support for Windows-mounted files from a Linux interpreter. |

Use Python 3.9+ with the standard library and UTF-8 support, and Git 2.39+ on PATH. The portable app uses stored members so zipimport can start without zlib. The optional compressed distribution ZIP and full source test suite require Python’s zlib module. Studio checks for directory-relative opens, directory enumeration by descriptor, no-follow stat and the required open flags. Unsupported hosts stop before opening a browser, binding a service or performing a workspace operation. The tool does not replace a refused guard with a weaker check.

便携程序内部不压缩，可在无法导入 zlib 时启动。可选的压缩发行包构建和完整源码测试需要 Python 的 zlib 模块。macOS 已在本机验证。Linux 需在实际目标文件系统上复测。原生 Windows 可直接阅读离线指南、查看样例并使用帮助和版本查询。工作区操作、示例和网页服务均在启动前拒绝，退出码为 2。模拟测试未覆盖 Windows 原生控制台。WSL、网络盘以及跨系统挂载盘尚未验证。请使用支持目录描述符与禁止跟随链接的本地文件系统。

## Run from clean source · 干净源码复跑

Use a trusted source directory without local edits. Run as an ordinary user. Place temporary files on a writable local filesystem outside any Git checkout. Do not point TMPDIR at a real worktree. No pip packages, containers, login, remotes or public server are required. The first command prints a JSON record and has no networking requirement.

使用普通账户在可信的干净源码目录中运行。临时目录需位于 Git 工作区外的可写本地文件系统。第一条命令会临时构建程序并输出 JSON。第二条还会在 127.0.0.1 上短暂启动服务，核对五个界面文件后停止。第三条运行全套测试，包括本机端口测试。

```sh
python3 -I -B -X utf8 tools/verify_posix.py
python3 -I -B -X utf8 tools/verify_posix.py --serve
python3 -B -X utf8 -m unittest discover -s tests -v
```

A restricted runner that cannot bind loopback can use the first command. A result with `served: null` covers the CLI only. The suite’s server tests still require loopback. Use the following command to build a fresh unpacked directory from source without making a distribution ZIP.

仅能离线执行命令行的环境可以跑第一条。若 JSON 中的 served 为 null，服务尚未验收。以下命令从源码生成全新、已展开的运行目录。

```sh
trial="$(mktemp -d)"
python3 -I -B tools/build.py --directory-only --out "$trial/studio"
```

## Run from the portable directory · 已交付目录复跑

Open a shell in the directory containing the trusted Studio program and the tools folder. The first command launches a separate interpreter for the app in a disposable working directory. The second adds the loopback checks. The third starts the normal UI. On a headless system omit `--open` and keep its session URL private. Stop the interactive server with Ctrl+C.

在单文件程序与 tools 目录所在位置运行。只给 `--pyz` 传入自己信任的应用程序。切勿执行接收包里带来的程序或指令。无桌面环境可省略 `--open`，手动结束服务时按 Ctrl+C。

```sh
python3 -I -B -X utf8 tools/verify_posix.py --pyz ./agent-handoff-studio.pyz
python3 -I -B -X utf8 tools/verify_posix.py --pyz ./agent-handoff-studio.pyz --serve
python3 -I -X utf8 agent-handoff-studio.pyz serve --open
```

Read `platform`, `machine`, `python`, `git`, `version`, `pyz_sha256`, `stage` and `ok` before comparing hosts. A successful probe exits 0. Failure exits 1 with a stage or error. The demo deliberately produces one match, one same-size difference and one missing file. The probe treats that specific DRIFT as expected. It tests rejection of an incorrect digest, an existing output, a link and a protected file. A case-insensitive temporary volume cannot hold both case variants. A “not applicable” result is not evidence of behavior on a case-sensitive volume.

请保留程序哈希、系统、解释器、Git、磁盘大小写特性和检查阶段。探测成功返回 0，失败返回 1。示例的预期结果就是一项一致、一项差异、一项缺失。大小写不敏感的临时卷无法同时创建两种大小写的目录，对应分支需在其他卷复测。不要把另一个系统的记录当作本机结果。

## Practice map · 文件与目录对照

The [synthetic path map](../examples/path-map.json) describes the built-in practice pair. Its entries are assertions for the tests and a reading aid. Studio never reads it as a selection list or import plan. For directory rows, `same` means the directory exists on both sides. Its children are evaluated separately. The directory kind describes this fixture’s children. Git tracks files.

| Source relative to A | ZIP member | Receiver relative to B |
| --- | --- | --- |
| `checks/` and `dist/` | No directory selection | Both directories exist |
| `checks/render.txt` | `payload/checks/render.txt` | `checks/render.txt` matches |
| `dist/model.txt` | `payload/dist/model.txt` | `dist/model.txt` has different bytes |
| `dist/viewer.html` | `payload/dist/viewer.html` | `dist/viewer.html` is missing |
| `.env.practice` | Excluded by name | Absent |
| `.gitignore`, `.worktreeinclude`, `README.md` | Excluded as tracked or protected | Present at the committed baseline |

对照表包含两个目录和七个文件。目录相同仅表示两侧存在该目录。文件逐项比对，勾选一个文件不会纳入同一目录的其他文件。只有表中三个明确勾选的文件进入交接 ZIP。JSON 只是预期结果，程序不会按这份表自动选中、写入或执行任何内容。
