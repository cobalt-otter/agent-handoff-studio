#!/bin/sh
set -eu
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null || ! command -v git >/dev/null; then
    printf '%s\n' '需要本地 Python 3.9+ 和 Git 2.39+ / Install Python 3.9+ and Git 2.39+ first.'
    exit 2
fi
if [ ! -f ./agent-handoff-studio.pyz ]; then
    printf '%s\n' '此启动器需要同目录的发行程序。 / Keep this launcher beside the released .pyz.' \
        '从可信的源码根目录启动 / From the trusted source root run' \
        'python3 -B -X utf8 -m studio serve --open'
    exit 2
fi
exec python3 -I -X utf8 ./agent-handoff-studio.pyz serve --open
