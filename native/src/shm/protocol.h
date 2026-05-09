#pragma once

#include <atomic>
#include <cstdint>
#include <cstring>

namespace telelink::shm {

// 协议版本号
constexpr uint64_t kProtocolVersion = 1;

// Magic 标识：TELINK01（小端序）
constexpr char kMagic[8] = {'T', 'E', 'L', 'I', 'N', 'K', '0', '1'};

// Segment 最小大小：仅头部（128 字节）
constexpr size_t kHeaderSize = 128;
constexpr size_t kMinSegmentSize = kHeaderSize;

// 标志位定义
enum class SegmentFlag : uint32_t {
    READY = 0x00000001,     // C++ 进程已就绪
    SHUTDOWN = 0x00000002,  // Python 请求关闭
    ERROR = 0x00000004,     // C++ 发生错误
};

// 共享内存段头部（64 字节，固定布局）
// 注意：此结构体同时在 C++ 和 Python 侧使用，任何修改必须同步
#pragma pack(push, 1)
struct SegmentHeader {
    char magic[8];                        // "TELINK01"
    uint64_t version;                     // 协议版本号
    uint64_t segment_size;                // 整个 segment 的大小
    alignas(8) std::atomic<uint64_t> heartbeat_cpp;  // C++ 心跳计数器
    alignas(8) std::atomic<uint64_t> heartbeat_py;   // Python 心跳计数器
    alignas(4) std::atomic<uint32_t> flags;          // 状态标志位
    uint8_t reserved[84];                 // 预留扩展（保持 128 字节对齐）

    void init(uint64_t seg_size) {
        std::memcpy(magic, kMagic, sizeof(magic));
        version = kProtocolVersion;
        segment_size = seg_size;
        heartbeat_cpp.store(0, std::memory_order_release);
        heartbeat_py.store(0, std::memory_order_release);
        flags.store(0, std::memory_order_release);
        std::memset(reserved, 0, sizeof(reserved));
    }

    bool valid() const {
        return std::memcmp(magic, kMagic, sizeof(magic)) == 0
            && version == kProtocolVersion
            && segment_size >= kMinSegmentSize;
    }
};
#pragma pack(pop)

static_assert(sizeof(SegmentHeader) == 128, "SegmentHeader must be exactly 128 bytes");

// 标志位操作辅助函数
inline void set_flag(SegmentHeader* header, SegmentFlag flag) {
    uint32_t expected = header->flags.load(std::memory_order_relaxed);
    uint32_t desired;
    do {
        desired = expected | static_cast<uint32_t>(flag);
    } while (!header->flags.compare_exchange_weak(
        expected, desired,
        std::memory_order_release,
        std::memory_order_relaxed));
}

inline void clear_flag(SegmentHeader* header, SegmentFlag flag) {
    uint32_t expected = header->flags.load(std::memory_order_relaxed);
    uint32_t desired;
    do {
        desired = expected & ~static_cast<uint32_t>(flag);
    } while (!header->flags.compare_exchange_weak(
        expected, desired,
        std::memory_order_release,
        std::memory_order_relaxed));
}

inline bool test_flag(const SegmentHeader* header, SegmentFlag flag) {
    return (header->flags.load(std::memory_order_acquire)
            & static_cast<uint32_t>(flag)) != 0;
}

} // namespace telelink::shm
