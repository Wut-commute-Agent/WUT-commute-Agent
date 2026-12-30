// planner_cli：把规划器包成一个命令行程序。
// 契约：stdin 读 PlannerRequest JSON，stdout 写 PlannerResponse JSON。
// 用法：planner_cli <graph.json> < request.json   （也兼容 planner_cli --graph <graph.json>）
//       planner_cli --serve <graph.json>          （常驻模式：载图一次，按行收发紧凑 JSON）
// 退出码：0 业务结果（OK / NO_ROUTE，含 DEADLINE_INFEASIBLE）；
//         2 请求非法（JSON 解析失败 / INVALID_REQUEST）；
//         3 内部错误 / 图数据不可用（PLANNER_ERROR）。

#include <exception>
#include <iostream>
#include <sstream>
#include <string>

#include <nlohmann/json.hpp>

#include "graph.hpp"
#include "planner.hpp"

namespace {
using Json = nlohmann::json;

void write_line(const std::string& s) {
    std::cout << s << '\n';
    std::cout.flush();
}

Json protocol_error(const std::string& code, const std::string& message) {
    Json j;
    j["protocol_error"] = true;
    j["code"] = code;
    j["message"] = message;
    return j;
}

int serve_mode(const std::string& graph_path) {
    wut::Graph g;
    std::string gerr;
    if (!wut::load_graph(graph_path, g, gerr)) {
        write_line(protocol_error("PLANNER_ERROR", gerr).dump());
        return 3;
    }
    Json ready;
    ready["ready"] = true;
    ready["schema_version"] = "0.2";
    ready["graph_version"] = g.version;
    write_line(ready.dump());

    std::string line;
    while (std::getline(std::cin, line)) {
        Json request;
        try {
            request = Json::parse(line);
        } catch (const Json::exception&) {
            // Parser diagnostics may contain the invalid UTF-8 bytes themselves.
            write_line(protocol_error("INVALID_REQUEST", "请求不是合法 JSON").dump());
            continue;
        }
        write_line(wut::run_with_graph(request, g));
    }
    return 0;
}
}  // namespace

int main(int argc, char** argv) {
    std::ios::sync_with_stdio(false);

    // 图参数：位置参数不变；额外容忍 "--graph <path>" 与 "--serve <path>"。
    bool serve = false;
    std::string graph_path;
    if (argc > 1 && std::string(argv[1]) == "--serve") {
        serve = true;
        if (argc > 2) graph_path = argv[2];
    } else if (argc > 1 && std::string(argv[1]) == "--graph") {
        if (argc > 2) graph_path = argv[2];
    } else if (argc > 1) {
        graph_path = argv[1];
    }

    if (serve) {
        if (graph_path.empty()) {
            write_line(protocol_error("PLANNER_ERROR",
                                      "缺少图数据文件参数（用法: planner_cli --serve <graph.json>）").dump());
            return 3;
        }
        return serve_mode(graph_path);
    }

    if (graph_path.empty()) {
        std::cout << wut::error_response(
                         "PLANNER_ERROR", "PLANNER_ERROR",
                         "缺少图数据文件参数（用法: planner_cli <graph.json> < request.json）", "")
                  << "\n";
        return 3;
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
        const std::string response = wut::run(request, graph_path);
        std::cout << response << "\n";
        // 退出码按响应 status 决定：INVALID_REQUEST→2，PLANNER_ERROR→3，OK/NO_ROUTE→0。
        std::string status = "PLANNER_ERROR";
        try {
            status = nlohmann::json::parse(response).value("status", std::string("PLANNER_ERROR"));
        } catch (const std::exception&) {
            status = "PLANNER_ERROR";
        }
        if (status == "INVALID_REQUEST") return 2;
        if (status == "PLANNER_ERROR") return 3;
        return 0;
    } catch (const std::exception& e) {
        std::cout << wut::error_response("PLANNER_ERROR", "PLANNER_ERROR",
                      std::string("规划器内部错误: ") + e.what(), "")
                  << "\n";
        return 3;
    }
}
