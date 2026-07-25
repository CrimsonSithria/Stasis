import socket, fcntl, struct, sys
ifn=b'eth0'
s=socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
def setip(cmd, ip):
    ifr=struct.pack('16sH2s4s8s', ifn, socket.AF_INET, b'\x00\x00', socket.inet_aton(ip), b'\x00'*8)
    fcntl.ioctl(s, cmd, ifr)
setip(0x8916, '172.16.0.2')      # SIOCSIFADDR
setip(0x891c, '255.255.255.0')   # SIOCSIFNETMASK
ifr=struct.pack('16sh', ifn, 0)
fl=struct.unpack('16sh', fcntl.ioctl(s,0x8913,ifr))[1]
fcntl.ioctl(s,0x8914,struct.pack('16sh', ifn, fl|0x1))  # up
print("eth0 172.16.0.2 up")
