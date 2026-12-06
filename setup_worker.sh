#!/bin/bash
# ══════════════════════════════════════════════════════════
# AudioEnhancerMAX — Edge Worker Setup for Termux (Android)
# Run this on your Android phone in Termux:
#   bash setup_worker.sh
# ══════════════════════════════════════════════════════════

set -e

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
WORKER_SOURCE="${WORKER_SCRIPT:-$SCRIPT_DIR/app/services/edge_worker.py}"
if [[ ! -f "$WORKER_SOURCE" ]]; then
    echo "Worker source not found. Run from a checkout or set WORKER_SCRIPT to your local edge_worker.py."
    exit 1
fi
WORKER_SOURCE="$(cd -- "$(dirname -- "$WORKER_SOURCE")" && pwd)/$(basename -- "$WORKER_SOURCE")"

echo "╔══════════════════════════════════════════════════╗"
echo "║  AudioEnhancerMAX — Edge Worker Setup            ║"
echo "║  Setting up your phone as a compute node...      ║"
echo "╚══════════════════════════════════════════════════╝"
echo ""

# 1. Update packages
echo "▶ [1/6] Updating Termux packages..."
pkg update -y && pkg upgrade -y

# 2. Install system dependencies
echo "▶ [2/6] Installing system dependencies..."
pkg install -y python git build-essential cmake libopenblas patchelf libsndfile

# 3. Install Python system packages (avoid compilation issues)
echo "▶ [3/6] Installing Python scientific packages..."
pkg install -y python-numpy python-scipy

# 4. Create project directory
echo "▶ [4/6] Setting up project directory..."
WORKER_DIR="$HOME/audioenhancer-worker"
mkdir -p "$WORKER_DIR"
cd "$WORKER_DIR"

# 5. Create virtual environment and install pip packages
echo "▶ [5/6] Installing Python packages..."
python3 -m venv --system-site-packages .venv
source .venv/bin/activate

# Termux maintains pip through its Python package.
python -m pip install --only-binary=:all: fastapi uvicorn python-multipart soundfile noisereduce httpx

# psutil doesn't support Android — skip it (worker has fallbacks)
python -m pip install --only-binary=:all: psutil 2>/dev/null || echo "⚠ psutil not available on Android (using /proc fallback)"

# Try pedalboard (may fail on some ARM devices)
python -m pip install --only-binary=:all: pedalboard 2>/dev/null || echo "⚠ pedalboard not available on this device (DSP will use fallback)"

# 6. Install the worker source from the local checkout or a trusted copy.
echo "▶ [6/6] Installing edge worker..."
if [[ ! "$WORKER_SOURCE" -ef edge_worker.py ]]; then
    install -m 0644 "$WORKER_SOURCE" edge_worker.py
fi

# Create launcher script
cat > start_worker.sh << 'LAUNCHER'
#!/bin/bash
cd "$(dirname "$0")"
source .venv/bin/activate

# Auto-detect device name
DEVICE_MODEL=$(getprop ro.product.model 2>/dev/null || echo "Android Device")
WORKER_NAME="${DEVICE_MODEL}"

echo "🚀 Starting AudioEnhancerMAX Edge Worker..."
echo "   Device: $DEVICE_MODEL"
echo "   HTTPS port: 8877"
echo ""

if [[ -z "${WORKER_TLS_CERT:-}" || -z "${WORKER_TLS_KEY:-}" ]]; then
    echo "Set WORKER_TLS_CERT and WORKER_TLS_KEY to the worker identity files. See docs/edge-computing.md."
    exit 1
fi
if [[ -z "${WORKER_HOST:-}" ]]; then
    echo "Set WORKER_HOST to this phone's Wi-Fi IPv4 address to enable LAN discovery."
fi
python3 edge_worker.py --host "${WORKER_HOST:-127.0.0.1}" --port 8877 --name "$WORKER_NAME"
LAUNCHER
chmod +x start_worker.sh

echo ""
echo "╔══════════════════════════════════════════════════╗"
echo "║  ✅ Setup complete!                              ║"
echo "║                                                  ║"
echo "║  Set WORKER_TLS_CERT and WORKER_TLS_KEY first.   ║"
echo "║    cd ~/audioenhancer-worker                     ║"
echo "║    WORKER_HOST=<phone-ip> ./start_worker.sh        ║"
echo "║                                                  ║"
echo "║  The worker announces on the selected interface. ║"
echo "║  Or add manually from AudioEnhancerMAX UI:       ║"
echo "║    Enter this phone's IP address + port 8877     ║"
echo "╚══════════════════════════════════════════════════╝"
