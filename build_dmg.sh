#!/bin/bash
# ──────────────────────────────────────────────
#  MikaRoll DMG Builder
#  使用 create-dmg 构建带自定义背景的安装镜像
# ──────────────────────────────────────────────
set -e

APP_NAME="MikaRoll"
APP_PATH="dist/${APP_NAME}.app"
DMG_NAME="MikaRoll Finall.dmg"
DMG_DIR="dist"
VOLUME_NAME="${APP_NAME}"
BG_IMG="image/dmg_arrow_bg.png"
ICON_PATH="image/icon.ico"

# 检查 .app 是否存在
if [ ! -d "$APP_PATH" ]; then
    echo "❌ 错误: 找不到 ${APP_PATH}，请先运行 PyInstaller 打包。"
    exit 1
fi

# 检查 create-dmg 是否已安装
if ! command -v create-dmg &> /dev/null; then
    echo "📦 正在通过 Homebrew 安装 create-dmg..."
    brew install create-dmg
fi



echo "📦 正在将本地 Playwright 内核注入到 .app/Contents/Resources（_MEIPASS 路径）..."
cp -R ./ms-playwright "$APP_PATH/Contents/Resources/"

echo "🔐 正在清理扩展属性并对所有 Mach-O 二进制进行签名..."
rm -rf "$APP_PATH/Contents/Resources/ms-playwright/.links"
# 移除 .dist-info / .data（包含损坏符号链接，不加 -type d）
find "$APP_PATH" -name "*.dist-info" -exec rm -rf {} + 2>/dev/null || true
find "$APP_PATH" -name "*.data" -exec rm -rf {} + 2>/dev/null || true
# 移除所有损坏的符号链接
find "$APP_PATH" -type l ! -e -delete 2>/dev/null || true
# 移除 Vulkan ICD JSON 清单（无法被 codesign 签名，headless Chrome 在 macOS 上不需要它）
find "$APP_PATH" -name "*icd*.json" -delete 2>/dev/null || true
# 清除所有扩展属性
xattr -cr "$APP_PATH" || true
# 精确识别并签名所有 Mach-O 二进制文件
find "$APP_PATH" -type f | while IFS= read -r f; do
    if file "$f" 2>/dev/null | grep -q "Mach-O"; then
        codesign --force --sign - "$f" 2>/dev/null || true
    fi
done
# 签名主 bundle（--ignore-resources 跳过 JSON/Python 等资源文件的哈希验证）
codesign --force --sign - --ignore-resources "$APP_PATH"

# 清理旧 DMG
rm -f "${DMG_DIR}/${DMG_NAME}"

echo "🎨 正在构建极简指引版 DMG 安装镜像..."

create-dmg \
    --volname "${VOLUME_NAME}" \
    --volicon "${ICON_PATH}" \
    --background "${BG_IMG}" \
    --window-pos 200 120 \
    --window-size 800 600 \
    --icon-size 180 \
    --icon "${APP_NAME}.app" 240 280 \
    --app-drop-link 560 280 \
    --text-size 14 \
    --no-internet-enable \
    "${DMG_DIR}/${DMG_NAME}" \
    "${APP_PATH}"

echo ""
echo "✅ DMG 构建完成: ${DMG_DIR}/${DMG_NAME}"
echo "🌸 感谢 sensei 把 Mika 带回家！"
