# What travels between worktrees · 工作树交接边界

## The workflow gap

A developer finishes a build in one checkout. Their next Codex or OpenCode session opens another worktree at the same commit. A release candidate, a test transcript and the browser entry point may each have different local histories. The useful question is whether these specific files exist **now**, at the intended relative paths, with the reviewed bytes. The receiving check must still work after the original checkout is gone.

The local comparison was made against official documentation on 2026-12-12. Codex, VS Code, OpenCode and Worktrunk behavior below is a documentation comparison. The native Git and Studio measurements are in [verification](verification.md).

| Existing mechanism | What it contributes | Decision for Studio |
| --- | --- | --- |
| [Codex local managed worktrees](https://learn.chatgpt.com/docs/environments/git-worktrees) | At creation, root `.worktreeinclude` patterns select ignored files. An ignored AGENTS.override.md is a documented automatic exception. Source symlinks are skipped and existing destinations stay in place. The feature is scoped to local managed worktrees. | Show the marker’s presence only. An existing destination can still have stale bytes. Never adopt its patterns as consent to share. |
| [VS Code worktrees](https://code.visualstudio.com/docs/sourcecontrol/branches-worktrees) | Experimental `git.worktreeIncludeFiles` selects ignored paths using settings. `git.worktreeSymlinkFolders` can instead share eligible ignored folders through links. | A copied file and a live alias need different handling. Studio blocks links and compares regular files independently. |
| [Worktrunk](https://worktrunk.dev/step/) | `wt step copy-ignored` supports source, target, include/exclude rules, dry-run and optional replacement. | Reuse existing provisioning tools outside the review. Studio does no provisioning. |
| [OpenCode worktrees](https://opencode.ai/docs/config/#worktrees) | The saved canonical checkout determines relative worktree placement. Strategies can vary by plugin. | Ask for a real local root. Do not infer a copy policy from another editor or search private session stores. |
| [Git worktree](https://git-scm.com/docs/git-worktree) and [Git bundle](https://git-scm.com/docs/git-bundle) | Worktrees have their own HEAD and index. A bundle transfers reachable Git history. Verification checks required history. | Read the actual worktree list and commit/tree identifiers. Check a separate history bundle on request. Export only the selected extra artifacts. |

**中文结论**　Codex 本地托管工作树的仓库根规则、VS Code 的实验性设置和 Worktrunk 的复制命令各有作用范围。OpenCode 可使用自定义工作树策略。任何创建时的复制行为都无法替代接收时对当前字节的核验。原生 Git bundle 处理历史，交接台补充精确选择的本地产物。不会读取编辑器的私有会话或把复制规则当作允许公开的清单。

## Reuse and separation of responsibilities

[RunPreflight](https://github.com/cobalt-otter/run-preflight) records task-start observations. [ShipReceipt](https://github.com/cobalt-otter/ship-receipt) checks a release against a target. [ActionReceipt](https://github.com/cobalt-otter/action-receipt) exercises retries on a synthetic ledger. Studio reads their selected JSON through [bounded adapters](receipts.md) and recalculates each summary at receipt. A ShipReceipt DRIFT can travel intact and produce a Studio MATCH. [FirstRun Card](https://github.com/cobalt-otter/first-run-card) tests a useful interaction with a reviewed recipe. Actual program execution stays separate.

RunPreflight 管开工事实，ShipReceipt 管发布事实，ActionReceipt 管重试效果，FirstRun Card 管首次操作。这里验证的是被选中的产物与记录有没有跟到正确的路径。旧回执记录失败时，该回执的两份文件仍然可以完全一致。

## Native Git and transfer format

Given an independently approved history bundle and an existing local root, run the following command from the release directory. The bundle path must end in `.bundle`.

```sh
python3 -I agent-handoff-studio.pyz bundle /path/to/checkout /path/to/history.bundle
```

`verified` means native Git accepted the prerequisites. `contains_head` means a listed tip equals the local HEAD. Neither flag establishes pack integrity, signature validity, ancestry of arbitrary commits, or the presence of an ignored artifact. There is no automatic history export, fetch or checkout. A history bundle can contain sensitive old commits. Keep it separate and review it independently.

交接 ZIP 使用未压缩的普通成员。首项 `manifest.json` 仅保存格式号、源提交和树，以及按精确相对路径排序的条目。每项记录类型、字节数、SHA-256、执行位标志。其余成员是 `payload/` 下同名文件。ZIP 本身不包含工作区绝对路径、分支、排除项清单或独立回执原文以外的额外文本。所选文件的完整原文可能包含个人路径，必须在发送前人工审阅。

The v1 profile uses canonical UTF-8 JSON, sorted keys and slash paths. If a receiving file has a different size, Studio records drift without reading its bytes. Other comparisons are bounded by the validated total size. Each item has `path`, `kind`, `size`, `sha256` and `executable`. It supports Git’s 40- and 64-digit identifiers. ZIP members are regular mode 0600 with a fixed 1980 timestamp, no compression, extras, encryption, comments, Zip64, split volumes, embedded commands or external attributes allowing execution. The reader checks the container layout before opening members, then verifies member bounds, CRCs and SHA-256. Duplicate or additional manifest fields, nonportable names, traversal, case/Unicode aliases, conflicting file/directory entries and unlisted members are errors. The verifier performs no extraction. Nested archives are opaque bytes. No authenticity, malware or secret-free guarantee follows.

## Trust and limits

- Supply an existing, trusted Git checkout and an ordinary local output parent. The Git database, local executable search path, browser and OS must be trusted. Pause writers. Checks detect many changes between scan and export, but do not create a filesystem snapshot. A hostile process concurrently rewriting Git metadata, mount points or parent directories is out of scope.
- Git reads its own metadata, committed trees, index and repository ignore files. Global/system Git settings, transport and helpers are disabled. Raw configuration values, remotes, keychains and agent history are never requested. No content hash is taken for tracked files. A modified tracked file can remain under the same HEAD. Verify source edits with an appropriate Git review.
- The index and HEAD union protects staged additions, removals and gitlinks. Git classifies other paths with NUL-delimited `check-ignore`. A scoped-out cache, nested repository or sensitive folder may be represented by a single blocked row. Its count is an inventory count, not a recursive count of everything under it.
- Each Git command is bounded to 15 s and 16 MiB of output. Up to 50,000 visited entries and 50,000 inventory rows. UTF-8 names only. Up to 64 path components, 255 bytes each and 1,024 bytes overall. Known aliases and ambiguous names are blocked. Different Unicode spellings can require manual review across filesystems.
- Regular selected files are opened read-only with no-follow directory descriptors and rechecked for replacement. Hardlinks, links, device files, FIFOs, unsafe names, repository metadata and recognized credential paths are excluded. Common plaintext markers stop export. Only selected payloads and relevant receiving files are examined for content. Never select credentials, personal work or unpublished team material. A seemingly harmless filename can still hide sensitive data.
- Reports and notes omit absolute workspace paths by design. The interactive inventory and CLI scan reveal local paths and blocked names to the operator. A receiver can deliberately check the source itself. An independent process and a different physical checkout cannot be proven by the ZIP.
- No database, account, analytics or cloud service. A fresh loopback service uses a random session token, exact host and origin, a fixed asset list, one operation at a time and one active preview. Tabs can invalidate one another. The browser keeps the token and language in session storage. Close the server after use.

**适用范围**　使用可信、本地、静止的 Git 元数据和文件系统。程序不会请求钥匙串、凭据助手、远端地址或代理历史。原生 Git 自行解析仓库元数据与忽略规则。扫描可在本机显示绝对路径和被阻止的名称。不要公开完整扫描结果。未提交源码、挂载点同时变动、被恶意改写的 Git 内部数据、压缩包内秘密、来源真实性和实际运行效果均需要单独处理。
