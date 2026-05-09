#include "shm/shm_manager.h"
#include "shm/protocol.h"

#include <iostream>
#include <string>
#include <cstdlib>
#include <csignal>
#include <thread>
#include <chrono>
#include <atomic>

using telelink::shm::ShmManager;
using telelink::shm::SegmentHeader;
using telelink::shm::SegmentFlag;
using telelink::shm::set_flag;
using telelink::shm::test_flag;

namespace {

// 全局退出标志（信号处理用）
std::atomic<bool> g_exit_requested{false};

void signal_handler(int) {
    g_exit_requested.store(true, std::memory_order_release);
}

void print_usage(const char* prog) {
    std::cerr << "Usage: " << prog << " [options]\n"
              << "Options:\n"
              << "  --shm-name <name>      Shared memory segment name (default: telelink_sync)\n"
              << "  --shm-size <bytes>     Segment size in bytes (default: 4096, min: 64)\n"
              << "  --heartbeat-ms <ms>    Heartbeat interval in ms (default: 50)\n"
              << "  --help                 Show this help\n";
}

} // anonymous namespace

int main(int argc, char* argv[]) {
    // 默认参数
    std::string shm_name = "telelink_sync";
    std::size_t shm_size = 4096;
    int heartbeat_ms = 50;

    // 解析参数
    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        if (arg == "--shm-name" && i + 1 < argc) {
            shm_name = argv[++i];
        } else if (arg == "--shm-size" && i + 1 < argc) {
            shm_size = std::strtoul(argv[++i], nullptr, 10);
        } else if (arg == "--heartbeat-ms" && i + 1 < argc) {
            heartbeat_ms = std::atoi(argv[++i]);
        } else if (arg == "--help") {
            print_usage(argv[0]);
            return 0;
        } else {
            std::cerr << "Unknown argument: " << arg << "\n";
            print_usage(argv[0]);
            return 1;
        }
    }

    if (heartbeat_ms < 10) heartbeat_ms = 10;
    if (heartbeat_ms > 5000) heartbeat_ms = 5000;

    // 注册信号处理
    std::signal(SIGINT, signal_handler);
    std::signal(SIGTERM, signal_handler);

    try {
        // 创建共享内存
        ShmManager shm(shm_name, shm_size);
        SegmentHeader* header = shm.header();

        std::cout << "[native] Shared memory created: " << shm_name
                  << " (size=" << shm_size << " bytes)\n";

        // 设置 READY 标志
        set_flag(header, SegmentFlag::READY);
        std::cout << "[native] READY flag set\n";

        // 心跳循环
        uint64_t heartbeat = 0;
        auto interval = std::chrono::milliseconds(heartbeat_ms);

        while (!g_exit_requested.load(std::memory_order_acquire)) {
            // 自增心跳计数器
            header->heartbeat_cpp.store(++heartbeat, std::memory_order_release);

            // 检查 Python 是否请求关闭
            if (test_flag(header, SegmentFlag::SHUTDOWN)) {
                std::cout << "[native] SHUTDOWN flag detected, exiting gracefully\n";
                break;
            }

            std::this_thread::sleep_for(interval);
        }

        // 清理：清除 READY，设置 ERROR（如果是信号退出）
        if (g_exit_requested.load(std::memory_order_acquire)) {
            set_flag(header, SegmentFlag::ERROR);
            std::cout << "[native] Exiting on signal\n";
        }

        std::cout << "[native] Final heartbeat count: " << heartbeat << "\n";
        return 0;

    } catch (const std::exception& e) {
        std::cerr << "[native] Fatal error: " << e.what() << "\n";
        return 1;
    }
}
