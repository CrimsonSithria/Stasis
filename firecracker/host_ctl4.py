import http.client, json, os, socket, subprocess, sys, time
FC=os.path.expanduser("~/stasis-fc"); API="/tmp/fcctl.sock"
UDS="/tmp/stasis-ctl-vsock.sock"; REQ_PORT=5000; RESP_PORT=5001
KEY=os.environ["ANTHROPIC_AUTH_TOKEN"]; DS="api.deepseek.com"; MODEL="deepseek-v4-flash"
IDLE=float(sys.argv[1]) if len(sys.argv)>1 else 30.0
class U(http.client.HTTPConnection):
    def __init__(s,p): super().__init__("localhost"); s._p=p
    def connect(s):
        so=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); so.connect(s._p); s.sock=so
def fc(m,p,b=None):
    c=U(API); c.request(m,p,body=(json.dumps(b).encode() if b else None),headers={"Content-Type":"application/json"})
    r=c.getresponse(); pl=r.read(); c.close()
    if r.status>=400: raise RuntimeError(f"{m} {p} {r.status} {pl[:200]}")
    return pl
def readn(s,n):
    d=b""
    while len(d)<n:
        c=s.recv(n-len(d))
        if not c: break
        d+=c
    return d
def deepseek(path, body):
    try: req=json.loads(body)
    except Exception: req={}
    req["model"]=MODEL
    c=http.client.HTTPSConnection(DS,timeout=180)
    c.request("POST","/anthropic"+path, body=json.dumps(req).encode(),
              headers={"Content-Type":"application/json","Authorization":"Bearer "+KEY,"anthropic-version":"2023-06-01"})
    r=c.getresponse(); pl=r.read(); c.close(); return pl
def deliver_response(resp):
    # host-initiated connection back to the guest (fresh, post-resume)
    cb=socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); cb.connect(UDS)
    cb.sendall(f"CONNECT {RESP_PORT}\n".encode())
    ack=b""
    while not ack.endswith(b"\n"):
        ch=cb.recv(1)
        if not ch: break
        ack+=ch
    cb.sendall(len(resp).to_bytes(4,"big")+resp); cb.close()
    return ack.strip()
if os.path.exists(API): os.remove(API)
proc=subprocess.Popen([f"{FC}/firecracker","--api-sock",API],stdout=open("/tmp/guest-console.log","w"),stderr=subprocess.STDOUT)
for _ in range(100):
    if os.path.exists(API): break
    time.sleep(0.02)
lp=UDS+f"_{REQ_PORT}"
for f in (UDS,lp):
    try: os.remove(f)
    except OSError: pass
ls=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); ls.bind(lp); ls.listen(8)
fc("PUT","/vsock",{"guest_cid":3,"uds_path":UDS})
fc("PUT","/boot-source",{"kernel_image_path":f"{FC}/vmlinux.bin","boot_args":"console=ttyS0 reboot=k panic=1 pci=off init=/stasis-init.sh"})
fc("PUT","/drives/rootfs",{"drive_id":"rootfs","path_on_host":"/tmp/agent-img/agent.ext4","is_root_device":True,"is_read_only":False})
fc("PUT","/machine-config",{"vcpu_count":2,"mem_size_mib":1024})
fc("PUT","/actions",{"action_type":"InstanceStart"})
print(f"VM booted (two-conn resp); idle-exit {IDLE}s",flush=True)
t_start=time.time(); calls=0; frozen_total=0.0
ls.settimeout(IDLE)
while True:
    try: conn,_=ls.accept()
    except socket.timeout:
        print(f"idle {IDLE}s -> agent finished",flush=True); break
    try:
        plen=int.from_bytes(readn(conn,4),"big"); path=readn(conn,plen).decode().strip()
        blen=int.from_bytes(readn(conn,4),"big"); body=readn(conn,blen); conn.close()
    except Exception:
        conn.close(); continue
    calls+=1
    t0=time.time(); fc("PATCH","/vm",{"state":"Paused"})
    resp=deepseek(path, body)
    fc("PATCH","/vm",{"state":"Resumed"}); dt=time.time()-t0; frozen_total+=dt
    try: ack=deliver_response(resp)
    except Exception as e: ack=f"DELIVER-ERR {e}"
    print(f"call#{calls} {path} req={blen}B resp={len(resp)}B FROZEN {dt*1000:.0f}ms deliver={ack}",flush=True)
wall=time.time()-t_start
print(f"=== SESSION: {calls} calls, wall={wall:.1f}s, frozen={frozen_total:.1f}s ({100*frozen_total/max(wall,1):.0f}% vCPU reclaimed) ===",flush=True)
proc.kill()
