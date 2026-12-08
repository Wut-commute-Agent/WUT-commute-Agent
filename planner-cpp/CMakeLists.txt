cmake_minimum_required(VERSION 3.16)
project(wut_planner LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "构建类型" FORCE)
endif()

add_executable(planner_cli
  src/main.cpp
  src/planner.cpp
)

# third_party 下是 vendored 的 nlohmann/json（MIT），头文件路径为 <nlohmann/json.hpp>
target_include_directories(planner_cli PRIVATE
  ${CMAKE_CURRENT_SOURCE_DIR}/src
  ${CMAKE_CURRENT_SOURCE_DIR}/../third_party
)

if(MSVC)
  # /utf-8 必须加：源码含中文，不加会按本地代码页解析导致乱码
  target_compile_options(planner_cli PRIVATE /W4 /utf-8)
else()
  target_compile_options(planner_cli PRIVATE -Wall -Wextra -Wpedantic)
  if(MINGW)
    # 静态链接运行时库：让 planner_cli.exe 不依赖 MinGW 的 DLL，
    # 后端用 ProcessBuilder 调它时不需要配置 PATH
    target_link_options(planner_cli PRIVATE -static -static-libgcc -static-libstdc++)
  endif()
endif()
