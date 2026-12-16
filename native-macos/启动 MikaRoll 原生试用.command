#!/bin/zsh
set -euo pipefail
source_dir="${0:A:h}"
project_dir="${source_dir:h}"
if [[ ! -x "$project_dir/.conda/bin/python" ]]; then
    print -u2 "未找到 .conda/bin/python。请先按项目 README 的「从源码运行」创建环境并安装依赖。"
    exit 1
fi
if ! xcrun --find swiftc >/dev/null 2>&1; then
    print -u2 "找不到 Swift 编译器。请先配置 Xcode 或 Command Line Tools。"
    exit 1
fi
cache_dir="$project_dir/scratch/mikaroll-native-prototype/编译缓存"
mkdir -p "$cache_dir"

export MIKAROLL_ROOT="$project_dir"
export PYTHONDONTWRITEBYTECODE=1
if [[ -d "$project_dir/ms-playwright" && -z "${PLAYWRIGHT_BROWSERS_PATH:-}" ]]; then
    export PLAYWRIGHT_BROWSERS_PATH="$project_dir/ms-playwright"
fi
# 兼容早期试用环境。新检出的源码直接使用项目 Python 环境和系统工具。
for deps in "$project_dir/scratch/mikaroll-optimization/deps" "$project_dir/scratch/mikaroll-audit/deps"; do
    if [[ -d "$deps" ]]; then
        export PYTHONPATH="${PYTHONPATH:+$PYTHONPATH:}$deps"
    fi
done
legacy_bin="$project_dir/scratch/mikaroll-minimal/dist/MikaRoll 2.1.1 Test.app/Contents/Frameworks/bin"
if [[ -d "$legacy_bin" ]]; then
    export PATH="$PATH:$legacy_bin"
fi
cd "$project_dir"
executable="$cache_dir/MikaRollNative"
sources=("$source_dir"/*.swift)
if [[ ! -x "$executable" || "$source_dir/启动 MikaRoll 原生试用.command" -nt "$executable" ]] ||
   { for file in "${sources[@]}"; do [[ "$file" -nt "$executable" ]] && break; done; [[ "$file" -nt "$executable" ]]; }; then
    staged="$(mktemp "$cache_dir/native.XXXXXXXX")"
    trap 'rm -f -- "$staged"' EXIT
    swiftc -O -module-cache-path "$cache_dir/modules" "${sources[@]}" -o "$staged"
    mv -f -- "$staged" "$executable"
    trap - EXIT
fi
exec "$executable" "$@"
