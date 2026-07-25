import socket, fcntl, struct
ifname=b'lo'
s=socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
addr=socket.inet_aton('127.0.0.1')
ifr=struct.pack('16sH2s4s8s', ifname, socket.AF_INET, b'\x00\x00', addr, b'\x00'*8)
fcntl.ioctl(s, 0x8916, ifr)   # SIOCSIFADDR
ifr=struct.pack('16sh', ifname, 0)
flags=struct.unpack('16sh', fcntl.ioctl(s, 0x8913, ifr))[1]  # SIOCGIFFLAGS
fcntl.ioctl(s, 0x8914, struct.pack('16sh', ifname, flags | 0x1))  # SIOCSIFFLAGS up
print("lo up 127.0.0.1")
