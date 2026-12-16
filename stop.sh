#!/bin/sh
# Stop every running my-ftp server (serve.py) and tray app (tray.pyw),
# then report whether the port is free. Usage: ./stop.sh [PORT]
PORT=${1:-8999}

echo "Looking for running my-ftp processes..."
found=0
for pat in 'serve\.py' 'tray\.pyw' 'myftp-server' 'myftp-tray'; do
    pids=$(pgrep -f "$pat" 2>/dev/null || true)
    for pid in $pids; do
        # never kill this script's own shell or its pgrep pipeline neighbours
        [ "$pid" = "$$" ] && continue
        cmd=$(ps -p "$pid" -o command= 2>/dev/null || true)
        case "$cmd" in *stop.sh*) continue ;; esac
        echo "pid=$pid :: $cmd"
        if kill "$pid" 2>/dev/null; then
            echo "  stopped pid $pid"
            found=1
        else
            echo "  FAILED to stop pid $pid"
        fi
    done
done
[ "$found" = 0 ] && echo "No running server or tray app found."

sleep 1
if python3 -c "import socket,sys; s=socket.socket(); s.settimeout(0.5); sys.exit(0 if s.connect_ex(('127.0.0.1', int(sys.argv[1]))) == 0 else 1)" "$PORT" 2>/dev/null; then
    echo "Port $PORT is still in use."
else
    echo "Port $PORT is now free."
fi
