# Verification record · 验收记录

## 1.0.2 · Focused regression checks / 本轮专项回归

On macOS arm64, a 320 px Chromium 159 keyboard replay against 1.0.1 returned HTTP 400 when verifying again after saving a report. The 1.0.2 replay returned 200, preserved both original files and reached MATCH after choosing the single matching artifact. Re-run from source with an installed Playwright and Chromium using `node tools/ui-regression.cjs`.

同一组合成测试中，单次命令行预览的完整目录扫描从三次减为两次，每端一次。扫描、打包、验收连续操作中，列举工作树从八次减为一次。交互式预览仍复查选择，发布前仍复查两端。上述数字为调用次数，耗时受机器负载影响。缺少发送 ZIP 且只保留两条报告校验记录、不同批次 ZIP 与报告混用的两组样本，旧版均返回 COMPLETE，新版均返回 DAMAGED。此前各版本的全量测试记录只适用于对应版本。

Local checks, 2026-12-12. All product input data was generated for this exercise. No private projects, raw credentials, account access, pushes, remote CI, external uploads or paid inference were needed. An earlier public tool’s locally installed Playwright and Chromium were reused only as development dependencies.

| Original 1.0.0 suite on macOS 27.2.1 arm64 | Outcome | Wall time reported by unittest |
| --- | --- | ---: |
| Python 3.9.6 and Git 2.56.1 | 62 passed | 14.477 s |
| Python 3.15.2 and Apple Git 2.54.0 | 62 passed | 15.091 s |

These runs include a 128 MiB sparse receiving file with a smaller manifest claim. A guarded reader proved no payload read was attempted after the size difference. An equal-size synthetic credential marker yielded a blocked comparison without a receiver hash.

## Portable checks added in 1.0.1 · 便携复测

See the [host-specific commands and synthetic file map](platforms.md). The clean-source tests now compare the sample’s two folders and seven files with actual scan, ZIP and receiver results. They also check the exact distribution inputs, inclusion of the MIT text in the app and directory, rejection of linked build inputs, ASCII terminal startup, the app with zlib import disabled, and unsupported-platform behavior before dispatch. The earlier 62-test record below the title is retained as the 1.0.0 baseline.

1.0.1 新增了按本机实际文件系统测量大小写特性、核对五个本地资源和模拟不支持平台的启动检查。Windows 分支在 macOS 上模拟，不能作为 Windows 或 Linux 的原生运行证据。上表保留了 1.0.0 的验收记录。

### Clean-source results for 1.0.1 · 干净源码实测

| macOS 27.2.1 arm64 | unittest | Portable program |
| --- | --- | --- |
| Python 3.9.6 and Git 2.56.1 | 73 passed in 70.377 s | Five local resources matched embedded bytes |
| Python 3.15.2 and Apple Git 2.54.0 | 73 passed in 74.007 s | Five local resources matched embedded bytes |

The two runs were concurrent. These are suite durations, not startup benchmarks. The 45-file staging snapshot contained only tracked source inputs. Its file hashes were unchanged after the tests. Both interpreters built the same portable program, SHA-256 `1c2c1cc97f21007e577dde6c9bad6d23fafa42bbf7cc302fbbfbacd968a66e9c`. The synthetic receiver produced one match, one byte difference and one missing path at the same commit. Both output sets audited as complete. The temporary volume was case insensitive and the two-case-directory probe reported “not applicable”.

The first Python 3.15 run exposed a simulation issue. Changing the host identifier before loading the host CLI dependencies caused a Windows-only standard library import on macOS. The revised test resolves the host dependencies before simulating the unsupported environment. It still removes the POSIX-only flags and checks exit status, diagnostics, and absence of dispatch. No native Windows or Linux execution took place.

两套 macOS 环境各通过 73 项，均从独立临时目录启动便携程序并核对五个本地资源。实测接收端为一项一致、一项同名异内容、一项缺件，两侧报告均完整。当前磁盘不区分目录名大小写，未覆盖区分大小写卷。首次模拟 Windows 时发现 Python 3.15 的宿主标准库加载顺序问题，修正测试后复跑通过。系统能力限制与模拟结论仍需和原生环境区分。

## Reproduce from source

Use a fresh target for each build. These commands assume a POSIX shell at the source root, Python 3.9+ and Git 2.39+. Test cases generate temporary data. The HTTP tests need permission to listen briefly on 127.0.0.1.

```sh
python3 -B -m unittest discover -s tests -v
trial="$(mktemp -d)"
python3 -B tools/build.py --directory-only --out "$trial/release"
python3 -I tools/benchmark.py "$trial/release/agent-handoff-studio.pyz" --serve
```

For the optional real browser path, use an existing trusted installation of Playwright with a compatible Chromium already installed. Supply its package directory using PLAYWRIGHT_MODULE if it is outside the usual Node search path. Set PLAYWRIGHT_BROWSERS_PATH according to that installation. These commands do not install packages.

```sh
node --check studio/static/app.js
node --check studio/static/messages.js
STUDIO_PYZ="$trial/release/agent-handoff-studio.pyz" node tools/ui-smoke.cjs
```

For off-the-shelf producer checks see [receipts](receipts.md). The standard tests use generated structures and require no other projects.

## Review rounds

| Round | Reproduction and findings | Resolution or remaining limit |
| --- | --- | --- |
| Git baseline | Native detached worktree at synthetic commit `c50ef8265cd82e5475bec15bad48374fbebe1942`. The source exposed seven entries. The detached checkout had the same three tracked files and none of the three selected artifacts. Native bundle prerequisites and advertised HEAD both matched. | Independent verification returned INCOMPLETE with three missing entries, even with a pinned ZIP. Same tree at a later empty commit yielded DRIFT in a separate test. |
| Adversarial inputs | Canonical ZIP checks initially accepted inconsistent local and central header fields. A same-name receiver directory was misreported as missing. A changed unselected file count was stale. | Added metadata and occupancy checks and refreshed counts. A separate sweep of a 772-byte synthetic Unicode ZIP rejected 2,316 one-byte variants. The suite preserves targeted mutations including dishonest manifests with correct CRCs. |
| File boundaries | Synthetic credential backups, prefixed assignments and token-like filenames exposed gaps. Native Git touched shared-index timestamps during listing. Staged removals could disappear from the index. | Added path and streaming checks and regressions for split indexes and the union of committed and staged paths. Symlinks, hardlinks, gitlinks, nested roots, aliases and oversized files have dedicated tests. Encoded or compressed secrets remain an operator concern. |
| Independent acceptance | Fifteen fresh CLI calls checked two same-name artifacts in different folders, moved ZIP, renamed sender, optional trusted hash, substituted bytes, different baselines, retry and injected receipt prose. | An output path that could not be re-opened was refused at export. Synthetic workspaces including Git files compared byte-for-byte before and after operations. Pasted notes omit imported text and names. |
| Usability and accessibility | Chromium 159.0.8154.6 with keyboard selection, focus, filters, three receiver states, wrong hash, session refresh, Chinese and English, guide, form labels and table roles. Layout widths 1340, 768, 390 and 320 CSS pixels. | Long identical prefixes hid the directory suffix. Added short tails, kept canonical paths available and removed sticky mobile obstruction. Retest found no horizontal document overflow. No screen reader, physical phone, Safari or Firefox run. |
| Performance | Fresh Python processes measured application startup, a sparse file, many paths, and an 8 MiB deterministic binary. | The credential detector now screens overlapping 16 KiB windows for necessary literal markers before invoking the more expensive expression. A marker-family regression covers window edges. See measurements below. |
| Recovery | Injected an out-of-space error after ZIP publication, a final report sync failure, a truncated ZIP, changed contents and a corrupted marker. | Audit distinguished incomplete and damaged data. A fresh destination succeeded, and the old directory and original workspaces were retained. No physical power cut or hostile concurrent writer test. |
| Portability | macOS 27.2.1 arm64, Python 3.9.6 with Git 2.56.1 and Python 3.15.2 with Apple Git 2.54.0. Portable ZIP generated by one interpreter was read by the other. | Linux is untested here. Windows is intentionally unsupported. A mocked refusal branch does not constitute a native run. The launcher is an unsigned shell convenience, subject to local macOS policy. |

## Performance observations

Indicative arm64 macOS measurements during development using the Python 3.9.6 zipapp. Time includes interpreter startup. Filesystem caches were left alone. Wall-clock medians in milliseconds, except the single pack run. This comparison used one synthetic checkout for receiver readback to isolate hash cost. Independent acceptance used separate checkouts.

| Measurement | Earlier implementation | With literal screening | Runs per version |
| --- | ---: | ---: | ---: |
| Scan seven entries | 170.2 | 180.8 | 5 |
| Scan 2,008 entries including a 4 GiB sparse file | 193.4 | 208.4 | 5 |
| Preview 8 MiB | 721.1 | 371.3 | 3 |
| Export 8 MiB | 1,910.8 | 733.4 | 1 |
| Verify 8 MiB | 1,167.9 | 419.7 | 3 |

A separate run measured time from process launch to receiving the HTML, CSS and two JavaScript assets on loopback. The five samples were 209.4, 165.7, 164.5, 162.9 and 167.1 ms. Median 165.7 ms. Browser startup and rendering are excluded. The 4 GiB file was observed by size only. Timings do not predict performance for arbitrary data or hardware.

## 中文摘要

两组 macOS 环境各通过 62 项测试。仅用合成仓库、虚构实测记录和可信工具的离线运行结果。原生关联工作树与 Git bundle 的基线相同，三个产物仍然全部缺失。合成的同名同大小旧文件触发了差异，缺件、链接、目录占位和不同提交分别核对。真实旧工具输出还额外完成了七个格式判定和一次三文件独立交接。

测试中发现并修复了凭据备份名与前缀、ZIP 头部冲突、目录占位误报、排除计数过期、导出后不易恢复的路径、暂存移除边界和移动端遮挡问题。拆分索引会被 Git 更新访问相关元数据，当前拒绝使用。模拟写满、校验标记异常和截断后可以在新目录重试。尚未进行物理断电、Linux 原生测试、读屏器或跨浏览器实测。

后续最值得补的是 Linux 原生文件系统测试，覆盖大小写敏感、Unicode 路径、目录同步、关联工作树和权限拒绝。随后可用真实辅助技术复核键盘流程。请按实际平台记录结论。
