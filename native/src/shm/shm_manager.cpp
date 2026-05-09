#include "shm_manager.h"
#include "protocol.h"

#include <sys/mman.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <stdexcept>
#include <cstring>
#include <cerrno>
#include <iostream>

namespace telelink::shm {

// 内部名称格式：统一加 / 前缀
static std::string normalize_name(const std::string& name) {
    if (!name.empty() && name[0] == '/') {
        return name;
    }
    return "/" + name;
}

ShmManager::ShmManager(const std::string& name, std::size_t size) {
    if (size < kMinSegmentSize) {
        throw std::invalid_argument("shm size must be >= "
                                    + std::to_string(kMinSegmentSize));
    }

    name_ = normalize_name(name);
    size_ = size;
    owner_ = true;

    // 先尝试删除可能残留的旧共享内存（忽略错误）
    ::shm_unlink(name_.c_str());

    // 创建新的共享内存
    fd_ = ::shm_open(name_.c_str(), O_CREAT | O_RDWR | O_EXCL, 0666);
    if (fd_ < 0) {
        throw std::runtime_error("shm_open(create) failed for " + name_
                                 + ": " + std::strerror(errno));
    }

    // 设置大小
    if (::ftruncate(fd_, static_cast<off_t>(size_)) < 0) {
        ::close(fd_);
        ::shm_unlink(name_.c_str());
        fd_ = -1;
        throw std::runtime_error("ftruncate failed for " + name_
                                 + ": " + std::strerror(errno));
    }

    // 映射到内存
    data_ = ::mmap(nullptr, size_, PROT_READ | PROT_WRITE, MAP_SHARED, fd_, 0);
    if (data_ == MAP_FAILED) {
        ::close(fd_);
        ::shm_unlink(name_.c_str());
        fd_ = -1;
        data_ = nullptr;
        throw std::runtime_error("mmap failed for " + name_
                                 + ": " + std::strerror(errno));
    }

    // 初始化头部
    header_ = static_cast<SegmentHeader*>(data_);
    header_->init(static_cast<uint64_t>(size_));
}

ShmManager ShmManager::open(const std::string& name) {
    ShmManager manager;
    manager.name_ = normalize_name(name);
    manager.owner_ = false;

    // 打开已有的共享内存
    manager.fd_ = ::shm_open(manager.name_.c_str(), O_RDWR, 0666);
    if (manager.fd_ < 0) {
        throw std::runtime_error("shm_open(open) failed for " + manager.name_
                                 + ": " + std::strerror(errno));
    }

    // 获取大小
    struct stat st;
    if (::fstat(manager.fd_, &st) < 0) {
        ::close(manager.fd_);
        manager.fd_ = -1;
        throw std::runtime_error("fstat failed for " + manager.name_
                                 + ": " + std::strerror(errno));
    }
    manager.size_ = static_cast<std::size_t>(st.st_size);
    if (manager.size_ < kMinSegmentSize) {
        ::close(manager.fd_);
        manager.fd_ = -1;
        throw std::runtime_error("shm segment too small: " + manager.name_);
    }

    // 映射到内存
    manager.data_ = ::mmap(nullptr, manager.size_, PROT_READ | PROT_WRITE,
                           MAP_SHARED, manager.fd_, 0);
    if (manager.data_ == MAP_FAILED) {
        ::close(manager.fd_);
        manager.fd_ = -1;
        manager.data_ = nullptr;
        throw std::runtime_error("mmap failed for " + manager.name_
                                 + ": " + std::strerror(errno));
    }

    // 验证头部
    manager.header_ = static_cast<SegmentHeader*>(manager.data_);
    if (!manager.header_->valid()) {
        manager.release();
        throw std::runtime_error("shm header invalid for " + manager.name_);
    }

    return manager;
}

ShmManager::ShmManager() = default;

ShmManager::~ShmManager() {
    release();
}

ShmManager::ShmManager(ShmManager&& other) noexcept {
    swap(other);
}

ShmManager& ShmManager::operator=(ShmManager&& other) noexcept {
    if (this != &other) {
        release();
        swap(other);
    }
    return *this;
}

void ShmManager::release() noexcept {
    if (data_ != nullptr && data_ != MAP_FAILED) {
        ::munmap(data_, size_);
        data_ = nullptr;
    }
    if (fd_ >= 0) {
        ::close(fd_);
        fd_ = -1;
    }
    if (owner_ && !name_.empty()) {
        ::shm_unlink(name_.c_str());
        owner_ = false;
    }
}

void ShmManager::swap(ShmManager& other) noexcept {
    using std::swap;
    swap(name_, other.name_);
    swap(fd_, other.fd_);
    swap(data_, other.data_);
    swap(size_, other.size_);
    swap(owner_, other.owner_);
    swap(header_, other.header_);
}

void ShmManager::unlink(const std::string& name) {
    std::string n = normalize_name(name);
    ::shm_unlink(n.c_str());
}

} // namespace telelink::shm
