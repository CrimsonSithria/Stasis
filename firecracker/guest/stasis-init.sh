#!/bin/bash
mount -t devtmpfs dev /dev 2>/dev/null || true
mount -t proc proc /proc 2>/dev/null || true
python3 /opt/stasis/up_lo.py
exec > /dev/ttyS0 2>&1
echo "=== GUEST BOOT (freeze test) ==="
python3 /opt/stasis/guest_shim.py > /tmp/shim.log 2>&1 &
sleep 2
echo "shim proc: $(pgrep -f guest_shim || echo NONE)"
echo "guest making LLM call through shim..."
RAW=$(curl -s -m 60 -X POST http://127.0.0.1:8080/v1/messages -H "content-type: application/json" -d "{\"model\":\"claude-3\",\"max_tokens\":60,\"messages\":[{\"role\":\"user\",\"content\":\"reply with exactly: STASIS-FROZEN-OK\"}]}")
echo "RAW RESPONSE: [${RAW:0:300}]"
echo "SHIM LOG:"; cat /tmp/shim.log 2>/dev/null | head -20
echo "=== GUEST DONE ==="
exec sleep infinity
