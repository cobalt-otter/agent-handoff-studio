# Agent Handoff Studio

同一个 Git 提交，在接收方可能少了可运行的构建、实测记录，或者多了一份同名旧文件。交接台在本机列出文件边界，按你的选择生成一个最小 ZIP。接收方只需自己的工作区和 ZIP，就能重新检查提交、文件字节和执行位。

[English](README.md) · [离线练习](studio/static/guide.html) · [三种旧工具的回执](docs/receipts.md) · [设计与限制](docs/design.md) · [实测记录](docs/verification.md) · [MITNC-1.0 许可证](LICENSE)

## 直接运行

使用 Python 3.9+、Git 2.39+ 和现代浏览器。无需安装 pip 包。macOS arm64 已实测，Linux 待原生验证。可按[平台与启动验证](docs/platforms.md)中的命令在 Linux 上用合成文件复跑，并核对本机 JSON 记录。

原生 Windows 可以阅读离线教程、使用 `--help` 与 `--version`。其余操作依赖 POSIX 目录描述符和禁止跟随链接的文件访问能力。直接启动和 `serve` 也会在打开浏览器、监听端口或操作工作区之前显示双语提示并以 2 退出。尚未在 Windows 或 WSL 上实际运行。

在便携运行目录双击 macOS 的 `Start Agent Handoff Studio.command`，或在该目录打开终端运行下列命令。若系统限制双击，使用终端命令即可。

```sh
python3 -I -X utf8 agent-handoff-studio.pyz serve --open
```

从源码目录运行 `python3 -B -X utf8 -m studio serve --open`。终端会显示含本次会话标识的完整本机地址，请勿转发。只监听 `127.0.0.1`，按 Ctrl+C 结束服务。没有账号、常驻进程、云端同步或自动上传。

[合成路径映射](examples/path-map.json)列出两个目录和七个文件。[文件对照表](docs/platforms.md)说明源路径、ZIP 内位置和接收结果。两侧都有同名目录时，里面的文件仍可能缺失或不同。只有明确勾选的文件才会进入交接包。

## 第一次使用

1. 点击 **试用本地示例**。这会在全新临时目录中建立两份合成仓库。两端提交相同，源目录有三个可选文件。
2. 勾选 `checks/render.txt`、`dist/model.txt` 和 `dist/viewer.html`。预览中可核对摘要、相对路径、两端状态和排除原因。敏感占位文件不允许勾选。
3. 使用预填的新输出目录，点击 **生成交接包**。再点 **验收此交接包** 并开始验收。应看到一项一致、一项同名异内容、一项缺失，总结为 DRIFT。
4. 实际使用时，把源根目录换成你的可信本地仓库。接收方可以留空，或扫描后在 Git 工作树列表中选择。请暂停构建，人工通读要分享的文件，再确认选择。
5. 只传递已复核的 `handoff.zip`。通过独立可信渠道另发 SHA-256。接收方使用自己可信的交接台，在 **接收验收** 输入 ZIP、自己工作区的路径和摘要。保存报告时选择工作区外的新目录。

交接台不往两边的工作区写文件，不改分支，不推送，不自动解压或执行收到的代码。需要补件时先核对提交，从可信来源重新构建，或在隔离的新目录中人工审阅 payload。保留同名的两个版本。请勿把包直接解压覆盖到工作区。

## 验收结果怎么看

| 结论 | 可以据此判断 | 建议行动 |
| --- | --- | --- |
| MATCH | 提交与提交树相同，所选相对路径、SHA-256 和是否有任意执行位均一致 | 再单独检查未提交的源码、程序可运行性和回执来源 |
| DRIFT | 提交、提交树、字节或执行位有已知差异 | 展开具体条目，先核对基线，再比对两个版本。其他缺件仍逐项显示 |
| INCOMPLETE | 缺件、路径不安全、无法读取，或发送时未指定接收方 | 查看阻止原因，补足所需的本地证据后重新验收 |

接收端碰到同名目录、链接、子模块或已跟踪路径会停止读取并标为受阻。不同目录的同名文件各自验收。外部摘要为空时仍可检查内部一致性，无法确认收到的包是否为发送者原件。任何人都能生成自己的有效 ZIP 和配套摘要。

## 命令行练习

从发行目录运行。所有路径都指向全新练习目录。相对路径相对于运行命令时的当前目录，`--pick` 始终使用源工作区内的精确相对路径，分隔符为 `/`。每个命令均输出 JSON，验收发现差异会返回 1。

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

练习最后只选择两端一致的记录，返回 MATCH。实际交接请为 `verify` 增加 `--digest` 和独立取得的 64 位 SHA-256。命令行的 `pack` 对明确指定的条目现场预检，网页在预览与导出之间还会核对所选字节、执行位与接收方状态是否变化。

## 输出与恢复

| 文件 | 内容 |
| --- | --- |
| `handoff.zip` | 仅发送端生成。内含清单和 `payload/` 下所选文件的原始字节，ZIP 成员不带执行权限 |
| `report.json` | 本次提交、逐项摘要、验收差异和可识别的回执摘要。发送方另附排除原因计数 |
| `handoff.txt` | 可手动复制给代理的双语说明。只包含固定文字、摘要、提交和计数，不拼接导入文字或文件名 |
| `SHA256SUMS` | 最后写入的完整性记录。仅供本机核对，不能证明作者身份 |

遇到磁盘写满或中断，保留原目录，运行 `python3 -I agent-handoff-studio.pyz audit 目录路径`。COMPLETE 表示预期文件及记录相符，INCOMPLETE 表示缺项，DAMAGED 表示发现不合法或不匹配的内容。请在新目录重试，不复用旧目录。接收报告写入中断时可用原 ZIP 重新验收。

查看 `role`、`conflicts` 和 `next_step`，判断应重新打包还是重新验收。发送报告必须对应同一份 ZIP。目录完整性检查无法证明发送者身份或接收工作区一致。界面成功写入后会清空已用的目录栏，再次验收时留空即可只查看结果。

## 边界

- 支持普通本地 Git 根目录和由 Git 维护的关联工作树。已跟踪文件、暂存新增或移除的路径及子模块由 Git 单独处理。忽略判断使用仓库规则和 `.git/info/exclude`，隔离用户全局配置。只检查 `.worktreeinclude` 是否存在。
- 每项最多 512 MiB，合计 1 GiB，最多 256 项。超大文件显示大小而不读取内容。导出时在输出卷临时暂存，建议准备约两倍包大小的可用空间。
- 已知敏感路径、常见凭据特征、链接、特殊文件、部分缓存和嵌套仓库会被阻止。检测可能误报或漏报，尤其是压缩、加密或自行编码的数据。不要选择未经批准的内容。
- 仅使用可信 Git 元数据和稳定本地磁盘。拆分索引、配置包含、部分克隆、对象替代目录和某些自定义配置会被拒绝。没有核验完整源码工作区、作者签名、构建过程或程序能否启动。
- `verify`、`audit`、`bundle` 的结论需处理时返回 1。命令参数、输入、权限或包损坏错误返回 2。其余成功命令返回 0，发送成功并不代表接收端已通过。

原生 Git 历史交接、工具差异、数据边界和复测方法见[设计说明](docs/design.md)与[验证记录](docs/verification.md)。

## 许可范围

[MITNC-1.0 许可证](LICENSE)适用于贡献者有权授权的原创部分。外部工具、资料引用与用户所选文件的权利边界见[许可与引用说明](NOTICE.md)。
