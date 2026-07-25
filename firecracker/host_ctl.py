import http.client, json, os, socket, subprocess, time
FC=os.path.expanduser("~/stasis-fc"); API="/tmp/fcctl.sock"
UDS="/tmp/stasis-ctl-vsock.sock"; PORT=5000
KEY=os.environ["ANTHROPIC_AUTH_TOKEN"]; DS="api.deepseek.com"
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
def deepseek(path,body):
    req=json.loads(body); req["model"]="deepseek-v4-flash"; req.pop("stream",None)
    c=http.client.HTTPSConnection(DS,timeout=120)
    c.request("POST","/anthropic"+path,body=json.dumps(req).encode(),
              headers={"Content-Type":"application/json","Authorization":"Bearer "+KEY,"anthropic-version":"2023-06-01"})
    r=c.getresponse(); pl=r.read(); c.close(); return pl
if os.path.exists(API): os.remove(API)
proc=subprocess.Popen([f"{FC}/firecracker","--api-sock",API],stdout=open("/tmp/guest-console.log","w"),stderr=subprocess.STDOUT)
for _ in range(100):
    if os.path.exists(API): break
    time.sleep(0.02)
lp=UDS+f"_{PORT}"
try: os.remove(UDS); os.remove(lp)
except OSError: pass
ls=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); ls.bind(lp); ls.listen(4); ls.settimeout(45)
fc("PUT","/vsock",{"guest_cid":3,"uds_path":UDS})
fc("PUT","/boot-source",{"kernel_image_path":f"{FC}/vmlinux.bin","boot_args":"console=ttyS0 reboot=k panic=1 pci=off init=/stasis-init.sh"})
fc("PUT","/drives/rootfs",{"drive_id":"rootfs","path_on_host":"/tmp/agent-img/agent.ext4","is_root_device":True,"is_read_only":False})
fc("PUT","/machine-config",{"vcpu_count":1,"mem_size_mib":512})
fc("PUT","/actions",{"action_type":"InstanceStart"})
print("VM booted; awaiting guest LLM call...",flush=True)
try:
    conn,_=ls.accept()
    plen=int.from_bytes(readn(conn,4),"big"); path=readn(conn,plen).decode().strip()
    blen=int.from_bytes(readn(conn,4),"big"); body=readn(conn,blen)
    print(f"guest call {path} ({blen}B) -> FREEZE",flush=True)
    t0=time.time(); fc("PATCH","/vm",{"state":"Paused"}); tp=time.time()
    resp=deepseek(path,body); tc=time.time()
    fc("PATCH","/vm",{"state":"Resumed"}); t1=time.time()
    print(f"FROZEN {(t1-t0)*1000:.0f}ms total | pause {(tp-t0)*1000:.0f}ms, deepseek(offbox) {(tc-tp)*1000:.0f}ms, resume {(t1-tc)*1000:.0f}ms",flush=True)
    conn.sendall(len(resp).to_bytes(4,"big")+resp); conn.close()
    time.sleep(3)
except socket.timeout:
    print("TIMEOUT waiting for guest call",flush=True)
finally:
    proc.kill()
