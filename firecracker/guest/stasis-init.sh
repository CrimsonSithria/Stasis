#!/bin/bash
mount -t devtmpfs dev /dev 2>/dev/null || true
mount -t proc proc /proc 2>/dev/null || true
python3 /opt/stasis/up_lo.py 2>/dev/null
python3 /opt/stasis/up_eth.py 2>/dev/null
exec > /dev/ttyS0 2>&1
echo "=== GUEST: real claude coding session (TCP control) ==="
python3 /opt/stasis/guest_shim.py > /dev/null 2>&1 &
sleep 2
su agent -c 'cd /tmp && ANTHROPIC_BASE_URL=http://127.0.0.1:8080 ANTHROPIC_AUTH_TOKEN=dummy ANTHROPIC_MODEL=deepseek-v4-flash ANTHROPIC_SMALL_FAST_MODEL=deepseek-v4-flash claude -p "Create /tmp/fib.py with a memoized fibonacci function plus a line printing fib(10), then run python3 /tmp/fib.py and tell me the output." --permission-mode bypassPermissions 2>&1 | tail -6'
echo "=== CODING DONE; fib.py exists: $(test -f /tmp/fib.py && echo yes || echo no) ==="
exec sleep infinity
