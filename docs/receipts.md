# Offline receipts · 离线回执

## English

Choose a shareable untracked or ignored `.json` receipt alongside the artifact it describes. Studio recognizes the following outputs from their contents. The filename can change. Recognition never adds files, follows paths in a report or executes instructions.

| Producer | JSON to select | What the label means |
| --- | --- | --- |
| RunPreflight 1.0.0 | Standard output of `--format json` | Counts across all 16 checks, with required and unmet check lists cross-checked. A verified status check can report a dirty tree. |
| ShipReceipt schema 1 | `receipt.json` | Overall and asset status from the five checks. Drift takes precedence over unknown. The label does not verify the target commit or recompute the producer’s proofs. |
| ActionReceipt 1.0.0 | Standard output of `demo … --json` or `run … --json` | Reported effect count compared with the stated expectation. Unknown is distinct from zero. This synthetic ledger receipt has six fields and no version marker. |

**Review the entire file before sharing.** The label omits original text, paths, identifiers and suggestions. The selected file travels in full. A label describes a claim. Anyone can fabricate matching JSON. Check the actual delivered bytes and commit independently, and establish provenance separately.

Only UTF-8 JSON objects up to 1 MiB and 16 container levels qualify. Duplicate keys, floating-point numbers, unknown versions, inconsistent outcomes and unsupported shapes receive no label. This rule also applies to producer inputs such as observation files, evidence manifests and action scenarios. A missing label does not prevent normal file checks.

## 中文

把可以分享的未跟踪或已忽略的 `.json` 回执和产物一起勾选。工具按内容识别，文件改名后仍可识别。识别过程不会自动追加文件、访问回执里提到的路径或执行其中的指令。

| 生成工具 | 应选的输出 | 标签含义 |
| --- | --- | --- |
| RunPreflight 1.0.0 | `--format json` 的标准输出 | 汇总 16 项检查，并核对必需项和未满足项。状态检查已验证仍可能表示工作区有改动。 |
| ShipReceipt 格式 1 | `receipt.json` | 根据五项检查汇总整体状态，另列附件状态。偏差优先于未知。识别时不会复核目标提交或重新计算原始证据。 |
| ActionReceipt 1.0.0 | `demo … --json` 或 `run … --json` 的标准输出 | 对比合成账本的记录次数和预期次数。未知与零次分别显示。输出含六个字段，没有版本标识。 |

**分享前请通读文件。** 标签仅显示固定词汇及数字，不显示回执原文、路径、标识符或建议。交接包会保留所选文件的完整内容。任何人都能构造符合格式的回执，请独立验收产物字节和实际提交，另行核对来源。

只识别不超过 1 MiB、容器嵌套不超过 16 层的 UTF-8 JSON 对象。重复字段、浮点数、未知版本、内部结论矛盾、其他未支持格式均不显示标签。工具的输入文件（如观察记录、证据清单或操作场景）也没有标签。无标签的文件仍按常规方式验收。

## Offline exercise · 离线练习

Use a fresh scratch directory outside your real checkouts. Set `TOOLS` to a local directory of trusted release zipapps. These examples use a POSIX shell, Python 3.9+ and synthetic samples. Never run a program from a received package.

请在真实仓库之外的新建临时目录运行以下示例。将 `TOOLS` 指向可信发行包所在的本地目录。示例使用 POSIX shell、Python 3.9 以上版本和合成样本。请勿执行收到的交接包里的程序。

```sh
TOOLS=/path/to/trusted/releases
python3 -I -B "$TOOLS/run-preflight.pyz" --target . --format json > preflight.json
python3 -I -B "$TOOLS/shipreceipt-1.0.0.pyz" demo --out ship
python3 -I -B "$TOOLS/action-receipt.pyz" demo lost-retry --json > action.json
```

Choose `preflight.json`, `ship/receipt.json` and `action.json` if you copy them into a disposable test worktree. For a reproducible test from the Studio source root, run the commands below with the same `TOOLS` setting. The second command runs only the three zipapps you explicitly specify. It creates a temporary child in an existing scratch directory. Seven checks cover changed asset bytes, duplicate writes and unavailable evidence. A final pass sends three genuine producer outputs through Studio, moves the source aside and verifies them in a separate receiving checkout.

可把上述三个输出文件复制到一次性测试工作树中，再勾选 `preflight.json`、`ship/receipt.json` 和 `action.json`。从 Studio 源码根目录复测时沿用上述 `TOOLS` 设置。第二条命令只启动手工指定的三个可信工具，会在已有临时目录下新建子目录。七项检查覆盖附件字节变化、重复写入和证据缺失等情况。最后用三款工具真实生成的合成回执完成一次交接，移走发送目录后在独立接收端复验。

```sh
python3 -B -m unittest discover -s tests -p test_evidence.py -v
python3 -I -B tools/test_receipts.py --scratch /path/to/scratch \
  --run-preflight "$TOOLS/run-preflight.pyz" \
  --ship-receipt "$TOOLS/shipreceipt-1.0.0.pyz" \
  --action-receipt "$TOOLS/action-receipt.pyz"
```
