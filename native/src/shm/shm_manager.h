#pragma once

#include <string>
#include <cstddef>
#include <cstdint>

namespace telelink::shm {

// 前向声明
struct SegmentHeader;

// POSIX 共享内存管理器（RAII）
class ShmManager {
public:
    // 创建新的共享内存段（若已存在则先删除）
    // name: 共享内存名称（不要带 / 前缀，内部会自动加）
    // size: 段大小（字节），必须 >= 64
    explicit ShmManager(const std::string& name, std::size_t size);

    // 打开已有的共享内存段
    static ShmManager open(const std::string& name);

    ~ShmManager();

    // 禁止拷贝，允许移动
    ShmManager(const ShmManager&) = delete;
    ShmManager& operator=(const ShmManager&) = delete;
    ShmManager(ShmManager&& other) noexcept;
    ShmManager& operator=(ShmManager&& other) noexcept;

    // 访问头部
    SegmentHeader* header() const { return header_; }

    // 访问原始数据指针
    void* data() const { return data_; }
    std::size_t size() const { return size_; }

    // 段名称（不带 / 前缀）
    const std::string& name() const { return name_; }

    // 静态方法：强制删除一个共享内存（即使当前进程没有打开它）
    static void unlink(const std::string& name);

private:
    std::string name_;      // 段名称（内部格式如 /telelink_sync）
    int fd_ = -1;           // shm_open 返回的文件描述符
    void* data_ = nullptr;  // mmap 映射的地址
    std::size_t size_ = 0;  // 映射大小
    bool owner_ = false;    // 是否是创建者（负责 init header）
    SegmentHeader* header_ = nullptr;  // 头部指针（data_ 的偏移 0）

    ShmManager();  // 默认构造（仅用于 open() 内部）

    void release() noexcept;
    void swap(ShmManager& other) noexcept;
};

} // namespace telelink::shm
