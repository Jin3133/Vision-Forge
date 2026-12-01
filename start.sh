#!/bin/bash
# Vision-Forge 一键启动脚本
# 用法: ./start.sh [--install] [--build] [--port=17077]

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BUILD=false
INSTALL=false
PORT=17077

for arg in "$@"; do
    case $arg in
        --install) INSTALL=true ;;
        --build) BUILD=true ;;
        --port=*) PORT="${arg#*=}" ;;
        *)
            echo "❌ 未知参数: $arg"
            exit 2
            ;;
    esac
done

echo "========================================"
echo "  Vision-Forge 教研平台"
echo "========================================"

# 优先使用项目自己的依赖环境，避免系统 Python 与项目不一致。
PYTHON="$SCRIPT_DIR/backend/.venv/bin/python"
if [ ! -x "$PYTHON" ]; then PYTHON="python3"; fi

# 1. 检查 Python 环境
if ! command -v python3 &>/dev/null; then
    echo "❌ 未找到 python3，请先安装 Python 3.9+"
    exit 1
fi

# 2. 按需安装依赖。默认启动不会静默修改 Python 环境。
if [ "$INSTALL" = true ]; then
    echo "📦 安装后端依赖..."
    "$PYTHON" -m pip install -r "$SCRIPT_DIR/backend/requirements.txt"
    echo "📦 安装前端依赖..."
    cd "$SCRIPT_DIR/frontend"
    npm ci
fi

# 3. 构建前端（如指定 --build）
if [ "$BUILD" = true ]; then
    echo "🔨 构建前端..."
    cd "$SCRIPT_DIR/frontend"
    if [ ! -d "node_modules" ]; then
        echo "❌ 缺少 frontend/node_modules，请先运行 ./start.sh --install --build"
        exit 1
    fi
    npm run build
    # 将构建产物复制到后端静态目录
    rm -rf "$SCRIPT_DIR/backend/static"
    cp -r dist "$SCRIPT_DIR/backend/static"
    echo "✅ 前端已构建到 backend/static/"
fi

# 4. 启动后端（自动检测前端静态文件）
cd "$SCRIPT_DIR/backend"
if ! "$PYTHON" -c "import fastapi, uvicorn" 2>/dev/null; then
    echo "❌ 后端依赖未安装，请先运行 ./start.sh --install"
    exit 1
fi
echo ""
echo "🚀 启动服务 http://localhost:$PORT"
echo "   按 Ctrl+C 停止"
echo ""

# 设置环境变量让后端知道前端静态文件位置
export FRONTEND_STATIC_DIR="$SCRIPT_DIR/backend/static"

exec "$PYTHON" -m uvicorn main:app --host 127.0.0.1 --port "$PORT"
