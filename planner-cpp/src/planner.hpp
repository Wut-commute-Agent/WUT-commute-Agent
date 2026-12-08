#pragma once
// 规划器对外接口：一个请求进，一个响应字符串出。
// 协议见 contract/v0.1/，本模块不定义自己的格式。

#include <string>

#include <nlohmann/json.hpp>

namespace wut {

// 处理一个请求，返回符合 response.schema.json 的 JSON 文本。
// 不抛异常：所有失败都映射成 status + error。
std::string run(const nlohmann::json& request, const std::string& graph_path);

// 统一构造错误响应（main.cpp 在 JSON 解析失败时也要用）。
std::string error_response(const std::string& status,
                           const std::string& code,
                           const std::string& message,
                           const std::string& hint);

}  // namespace wut
