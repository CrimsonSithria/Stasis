import socket, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
HOST_CID, PORT = 2, 5000
def log(m):
    import sys; open("/dev/console","w").write("[shim] "+m+"\n")
def readn(s,n):
    d=b""
    while len(d)<n:
        c=s.recv(n-len(d))
        if not c: break
        d+=c
    return d
class H(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    def log_message(self,*a): pass
    def do_POST(self):
        try:
            n=int(self.headers.get("Content-Length",0)); body=self.rfile.read(n)
            log(f"do_POST body={n}B; connecting vsock ({HOST_CID},{PORT})")
            vs=socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM); vs.settimeout(50); vs.connect((HOST_CID,PORT))
            log("vsock connected; sending")
            p=(self.path+"\n").encode()
            vs.sendall(len(p).to_bytes(4,"big")+p+len(body).to_bytes(4,"big")+body)
            log("sent; awaiting response")
            rl=int.from_bytes(readn(vs,4),"big"); resp=readn(vs,rl); vs.close()
            log(f"got response {len(resp)}B")
            ct="text/event-stream" if resp[:6]==b"event:" or resp[:5]==b"data:" else "application/json"
            self.send_response(200); self.send_header("Content-Type",ct)
            self.send_header("Content-Length",str(len(resp))); self.end_headers(); self.wfile.write(resp)
        except Exception as e:
            log("ERROR: "+repr(e)+"\n"+traceback.format_exc())
            self.send_response(500); self.end_headers()
    do_GET=do_POST
log("shim starting on 127.0.0.1:8080")
ThreadingHTTPServer(("127.0.0.1",8080),H).serve_forever()
