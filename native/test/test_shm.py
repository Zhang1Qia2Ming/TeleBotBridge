import mmap
import os
import struct
import time

shm_path = "/dev/shm/telelink_test"

# 运行此代码前，先运行 
"""
cd /home/teleai/telelink/native/build
./telelink_native --shm-name telelink_test --shm-size 4096 --heartbeat-ms 100
"""

# 打开共享内存文件（C++ 进程已经创建了它）
fd = os.open(shm_path, os.O_RDWR)
mm = mmap.mmap(fd, 4096, access=mmap.ACCESS_WRITE)
os.close(fd)

# ── 读取头部 ──
magic       = mm[0:8]
version     = struct.unpack("<Q", mm[8:16])[0]
seg_size    = struct.unpack("<Q", mm[16:24])[0]
hb_cpp_t0   = struct.unpack("<Q", mm[24:32])[0]
hb_py       = struct.unpack("<Q", mm[32:40])[0]
flags       = struct.unpack("<I", mm[40:44])[0]

print(f"Magic:        {magic}")
print(f"Version:      {version}")
print(f"SegmentSize:  {seg_size}")
print(f"Flags:        {flags:#x}  (READY={bool(flags & 0x01)})")
print(f"Heartbeat t0: {hb_cpp_t0}")

# 等 300ms 再读一次
time.sleep(0.3)

hb_cpp_t1 = struct.unpack("<Q", mm[24:32])[0]
print(f"Heartbeat t1: {hb_cpp_t1}")
print(f"Delta:        {hb_cpp_t1 - hb_cpp_t0}  (300ms / 100ms = 预期约 3)")

# ── 发送 SHUTDOWN 给 C++ ──
print("\n>>> 发送 SHUTDOWN 信号...")
mm[40:44] = struct.pack("<I", flags | 0x02)

mm.close()
