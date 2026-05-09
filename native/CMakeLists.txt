cmake_minimum_required(VERSION 3.16)
project(telelink_native VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

# 编译选项
add_compile_options(
    -Wall
    -Wextra
    -Wpedantic
    -O2
)

# 源文件
set(SOURCES
    src/main.cpp
    src/shm/shm_manager.cpp
)

# 可执行文件
add_executable(telelink_native ${SOURCES})

target_include_directories(telelink_native PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/src
)

# 链接 pthread（atomic 操作需要）
find_package(Threads REQUIRED)
target_link_libraries(telelink_native PRIVATE Threads::Threads)

# 安装目标
install(TARGETS telelink_native
    RUNTIME DESTINATION bin
)
