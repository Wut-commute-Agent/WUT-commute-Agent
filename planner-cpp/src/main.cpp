// planner_cli：把规划器包成一个命令行程序。
// 契约：stdin 读 PlannerRequest JSON，stdout 写 PlannerResponse JSON。
// 用法：planner_cli [graph.json] < request.json
// 退出码：0 正常（含 NO_ROUTE，那是业务结果）；2 请求非法；3 内部错误。

#include <exception>
#include <iostream>
#include <sstream>
#include <string>

#include <nlohmann/json.hpp>

#include "planner.hpp"

int main(int argc, char** argv) {
    std::ios::sync_with_stdio(false);

    std::string graph_path = "data/graph.sample.json";
    if (argc > 1) {
        graph_path = argv[1];
    }

    std::ostringstream buffer;
    buffer << std::cin.rdbuf();
    const std::string raw = buffer.str();

    if (raw.empty()) {
        std::cout << wut::error_response("INVALID_REQUEST", "BAD_REQUEST",
                      "标准输入为空：请通过 stdin 传入请求 JSON", "")
                  << "\n";
        return 2;
    }

    nlohmann::json request;
    try {
        request = nlohmann::json::parse(raw);
    } catch (const std::exception& e) {
        std::cout << wut::error_response("INVALID_REQUEST", "BAD_REQUEST",
                      std::string("请求不是合法 JSON: ") + e.what(), "")
                  << "\n";
        return 2;
    }

    try {
        std::cout << wut::run(request, graph_path) << "\n";
    } catch (const std::exception& e) {
        std::cout << wut::error_response("PLANNER_ERROR", "PLANNER_ERROR",
                      std::string("规划器内部错误: ") + e.what(), "")
                  << "\n";
        return 3;
    }
    return 0;
}
