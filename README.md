# Agent Handoff Studio

A receiving worktree can have the exact commit yet lack the runnable build, contain yesterday’s file under the same name, or be missing the test record. Select the artifacts that matter and give the next person a small, independently verifiable ZIP. Everything runs locally.

[中文指南](README.zh-CN.md) · [Offline walkthrough](studio/static/guide.html#en) · [Receipt adapters](docs/receipts.md) · [Design and limits](docs/design.md) · [Test evidence](docs/verification.md) · [MITNC-1.0](LICENSE)

## Start locally

Use Python 3.9+, Git 2.39+ and a modern browser. No pip packages or account are required. macOS arm64 has been tested. Linux is a target pending native validation. See the [Linux replay and platform guide](docs/platforms.md) for a one-command check and host-specific evidence.

On native Windows you can read the offline tutorial, use `--help` and query `--version`. Other commands, including bare startup and `serve`, exit 2 with guidance before opening the browser, starting the service or touching a checkout. Studio needs POSIX directory descriptors and no-follow file access. No native Windows or WSL test is claimed.

From the portable directory, use the macOS launcher or run the following command.

```sh
python3 -I -X utf8 agent-handoff-studio.pyz serve --open
```

From the source root use `python3 -B -X utf8 -m studio serve --open`. The server listens only on 127.0.0.1. Open the complete terminal URL if a browser does not appear. Keep that session URL private. Switch to English in the top bar. Stop the server with Ctrl+C.

The [example map](examples/path-map.json) covers seven files and two directories. See the [source → payload → receiver table](docs/platforms.md) for what travels. A directory present on both sides can still have missing or differing children. Only explicitly selected files enter the ZIP.

## Your first handoff

1. Choose **Try local example** to create two synthetic Git repositories in a fresh temporary directory. Confirm the full commit on both sides.
2. Select `checks/render.txt`, `dist/model.txt` and `dist/viewer.html`. Review the hashes, exclusions, sizes and receiver states. The sensitive placeholder stays blocked.
3. Create the package at the suggested unused location. Choose **Verify this package**, then **Verify package**. Expect one match, one same-name difference and one missing file. The overall result is DRIFT.
4. For real work, pause builds and enter a trusted Git root. The receiver is optional at export. You can select another linked worktree after the scan. Review the full contents of every file before including it.
5. Transfer only the reviewed `handoff.zip` and share its SHA-256 separately through a trusted channel. On the other machine, use a trusted copy of Studio and enter the receiving root, ZIP and hash. A new report folder outside all checkouts is optional.

Studio leaves both workspaces in place. It never pushes, checks out a branch, extracts a package, runs received programs or follows instructions in a receipt. For a missing file, check the commit and rebuild from trusted inputs or inspect the payload separately in a new, isolated directory. Preserve both versions of a differing file. Never unpack over a workspace.

## What the verdict means

| Verdict | Evidence | Next step |
| --- | --- | --- |
| MATCH | Same commit and committed tree. Every selected relative path matches by SHA-256 and presence of any executable bit. | Separately check provenance, local source edits and the first real run. |
| DRIFT | A known commit, tree, byte or executable-bit difference. Missing items stay visible. | Check the full baseline and compare the two versions. |
| INCOMPLETE | Missing file, blocked path, unavailable evidence or no receiver at sender review. | Resolve the specific gap and verify again. |

A directory, link, submodule or tracked file in the place of a receiving artifact blocks comparison. Two files with the same basename in separate directories are independent entries. An omitted external hash permits an internal consistency check. Anyone can create a new ZIP and matching hash. These checks do not authenticate the author.

## Try the CLI

Run these commands in the release directory. The practice pair, package and proof are created in fresh locations. Paths resolve from the process working directory. Each `--pick` is one exact source-relative path using slash separators. Commands emit JSON.

```sh
exercise="$(mktemp -d)"
python3 -I agent-handoff-studio.pyz demo --out "$exercise/pair"
src="$exercise/pair/source"
dst="$exercise/pair/receiver"
python3 -I agent-handoff-studio.pyz scan "$src" --receiver "$dst"
python3 -I agent-handoff-studio.pyz preview "$src" --receiver "$dst" --pick dist/model.txt --pick dist/viewer.html
python3 -I agent-handoff-studio.pyz pack "$src" --receiver "$dst" --pick checks/render.txt --out "$exercise/send"
python3 -I agent-handoff-studio.pyz audit "$exercise/send"
python3 -I agent-handoff-studio.pyz verify "$exercise/send/handoff.zip" --receiver "$dst" --out "$exercise/receive"
```

The final check deliberately picks only the matching record. For a real transfer add `--digest` and the independently received 64-character SHA-256 to `verify`. CLI packaging includes a fresh review of the named files. The UI also checks that the reviewed bytes, executable flags and receiver observations have stayed consistent since preview.

## Output and recovery

| Output | What it contains |
| --- | --- |
| `handoff.zip` | Sender only. A manifest and the selected bytes under `payload/`. ZIP members carry no execute permission. |
| `report.json` | Baselines, item hashes, local comparison and recognized receipt claims. The sender adds exclusion counts. |
| `handoff.txt` | Bilingual text to review and paste into an agent. Fixed text, hashes, commits and counts keep imported filenames and prose out of the note. |
| `SHA256SUMS` | Written last. Allows a local completeness check. |

After an interruption, keep the old folder and run `python3 -I agent-handoff-studio.pyz audit FOLDER`. COMPLETE indicates a matching set, INCOMPLETE indicates missing evidence, and DAMAGED indicates corrupt or inconsistent data. Resume by reviewing again and writing to a different new folder. A failed receiver report can be recreated from the original ZIP.

Read `role`, `conflicts` and `next_step` to decide whether to pack or verify again. A sender report must refer to the same ZIP. A complete folder cannot prove authorship or a receiving workspace match. The interface clears each destination after a successful write. Leave the report field blank to verify again without saving another copy.

## Operating limits

- Ordinary committed local Git roots and linked worktrees. Tracked paths, staged additions or removals and submodules stay under Git. Ignore decisions use repository rules and `.git/info/exclude` with global settings isolated. Only the presence of `.worktreeinclude` is checked.
- 256 items, 512 MiB each, 1 GiB overall. Larger files can be previewed by metadata. Allow approximately twice the package size for temporary staging and publication on the output volume.
- Known sensitive names, common credential patterns, links, special files, some caches and nested checkouts are excluded. Pattern checks can miss private or encoded content, especially inside archives. Share only files you have independently cleared.
- Use trusted Git internals and stable local storage. Split indexes, configuration includes, partial clones, alternates and some custom layouts are refused. No claim covers all uncommitted edits, signature verification, build provenance or runnability.
- Exit 1 indicates a nonmatching `verify`, `audit` or `bundle` result. Exit 2 indicates usage, input, permission or package validation errors. Other successes return 0. A successful export is independent of the receiving verdict.

See [design and native Git checks](docs/design.md), [verification and development](docs/verification.md) and [runtime notices](NOTICE.md).

## License

The [MITNC-1.0](LICENSE) covers the original work contributors can license. See [scope and attribution](NOTICE.md) for external tools, cited material and the independent rights attached to user-selected files.

本分支中本项目有权授权的原创材料使用 [MITNC-1.0](LICENSE)。已发布的旧版、第三方组件和单独标注许可的快照，均保留各自的原许可。
