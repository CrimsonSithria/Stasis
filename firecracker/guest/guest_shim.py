import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
HOST, PORT = "172.16.0.1", 9000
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
        n=int(self.headers.get("Content-Length",0)); body=self.rfile.read(n)
        c=socket.socket(); c.settimeout(240); c.connect((HOST,PORT))  # TCP survives the freeze
        p=(self.path+"\n").encode()
        c.sendall(len(p).to_bytes(4,"big")+p+len(body).to_bytes(4,"big")+body)
        rl=int.from_bytes(readn(c,4),"big"); resp=readn(c,rl); c.close()
        ct="text/event-stream" if resp[:6]==b"event:" or resp[:5]==b"data:" else "application/json"
        self.send_response(200); self.send_header("Content-Type",ct)
        self.send_header("Content-Length",str(len(resp))); self.end_headers(); self.wfile.write(resp)
    do_GET=do_POST
ThreadingHTTPServer(("127.0.0.1",8080),H).serve_forever()
