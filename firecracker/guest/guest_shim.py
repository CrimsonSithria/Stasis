import socket, threading, queue, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
HOST_CID, REQ_PORT, RESP_PORT = 2, 5000, 5001
Q = queue.Queue()
def log(m): open("/dev/console","w").write("[shim] "+m+"\n")
def readn(s,n):
    d=b""
    while len(d)<n:
        c=s.recv(n-len(d))
        if not c: break
        d+=c
    return d
def resp_listener():
    try:
        s=socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
        s.bind((socket.VMADDR_CID_ANY, RESP_PORT)); s.listen(8)
        log("resp_listener up on vsock:%d"%RESP_PORT)
        while True:
            c,_=s.accept()
            rl=int.from_bytes(readn(c,4),"big"); resp=readn(c,rl); c.close()
            log("resp_listener got %dB"%len(resp)); Q.put(resp)
    except Exception as e:
        log("resp_listener ERR "+repr(e))
threading.Thread(target=resp_listener, daemon=True).start()
class H(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    def log_message(self,*a): pass
    def do_POST(self):
        try:
            n=int(self.headers.get("Content-Length",0)); body=self.rfile.read(n)
            log("do_POST %dB; connecting host vsock(2,5000)"%n)
            vs=socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM); vs.connect((HOST_CID,REQ_PORT))
            p=(self.path+"\n").encode()
            vs.sendall(len(p).to_bytes(4,"big")+p+len(body).to_bytes(4,"big")+body); vs.close()
            log("request sent; waiting on Q")
            resp=Q.get(timeout=90)
            log("got resp %dB from Q"%len(resp))
            ct="text/event-stream" if resp[:6]==b"event:" or resp[:5]==b"data:" else "application/json"
            self.send_response(200); self.send_header("Content-Type",ct)
            self.send_header("Content-Length",str(len(resp))); self.end_headers(); self.wfile.write(resp)
        except Exception as e:
            log("do_POST ERR "+repr(e)); 
            try: self.send_response(500); self.end_headers()
            except Exception: pass
    do_GET=do_POST
log("shim v2 starting on 127.0.0.1:8080")
ThreadingHTTPServer(("127.0.0.1",8080),H).serve_forever()
