#pragma once
// 图模型与加载。第一阶段用 JSON 文件 + 内存，不引数据库。
// v0.2 新增：walk_p90（不确定性）、班车字段（departures/ride/board/mode_hint）。

#include <cstddef>
#include <cstdio>
#include <fstream>
#include <string>
#include <unordered_map>
#include <vector>

#include <nlohmann/json.hpp>

namespace wut {

using Json = nlohmann::json;

struct Node {
    std::string id;
    std::string name;
    std::string type;
};

struct Edge {
    std::string from;
    std::string to;
    bool walkable = false;
    int minutes = 0;        // walk_minutes（乘车边上是骑行/乘车的参考时长）
    int p90_minutes = 0;    // walk_p90_minutes，不确定性用
    double distance_m = 0.0;
    std::string confidence = "L-1";
    std::string source_type = "guess";
    std::string source_updated_at;
    std::string mode_hint;  // "" | "campus_bus" | "scooter"
    int ride_minutes = 0;
    int board_buffer = 0;   // 上车缓冲（分钟）
    std::vector<int> departures;  // 班次，当日分钟数
    std::string note;
};

struct Graph {
    std::string version = "unknown";
    std::string updated_at;
    std::vector<Node> nodes;
    std::vector<Edge> edges;
    std::unordered_map<std::string, std::size_t> node_index;

    bool has(const std::string& id) const {
        return node_index.find(id) != node_index.end();
    }
    const Node& node(const std::string& id) const {
        return nodes[node_index.at(id)];
    }
};

inline bool load_graph(const std::string& path, Graph& g, std::string& err) {
    std::ifstream f(path, std::ios::binary);
    if (!f) {
        err = "无法打开图数据文件: " + path;
        return false;
    }
    Json j;
    try {
        f >> j;
    } catch (const std::exception& e) {
        err = std::string("图数据不是合法 JSON: ") + e.what();
        return false;
    }
    if (!j.contains("nodes") || !j.at("nodes").is_array()) {
        err = "图数据缺少 nodes 数组";
        return false;
    }
    if (!j.contains("edges") || !j.at("edges").is_array()) {
        err = "图数据缺少 edges 数组";
        return false;
    }

    g.version = j.value("version", std::string("unknown"));
    g.updated_at = j.value("updated_at", std::string());

    for (const auto& n : j.at("nodes")) {
        Node node;
        node.id = n.value("id", std::string());
        node.name = n.value("name", std::string());
        node.type = n.value("type", std::string());
        if (node.id.empty()) {
            err = "存在 id 为空的节点";
            return false;
        }
        if (g.node_index.count(node.id) != 0) {
            err = "节点 id 重复: " + node.id;
            return false;
        }
        g.node_index[node.id] = g.nodes.size();
        g.nodes.push_back(node);
    }

    for (const auto& e : j.at("edges")) {
        Edge edge;
        edge.from = e.value("from", std::string());
        edge.to = e.value("to", std::string());
        edge.walkable = e.value("walkable", false);
        edge.minutes = e.value("walk_minutes", 0);
        edge.p90_minutes = e.value("walk_p90_minutes", edge.minutes);
        edge.distance_m = e.value("distance_m", 0.0);
        edge.confidence = e.value("confidence", std::string("L-1"));
        edge.mode_hint = e.value("mode_hint", std::string());
        edge.ride_minutes = e.value("ride_minutes", 0);
        edge.board_buffer = e.value("board_buffer_minutes", 3);
        edge.note = e.value("note", std::string());
        if (e.contains("departures") && e.at("departures").is_array()) {
            for (const auto& s : e.at("departures")) {
                if (!s.is_string()) continue;
                int h = 0, m = 0;
                if (std::sscanf(s.get<std::string>().c_str(), "%d:%d", &h, &m) == 2) {
                    edge.departures.push_back(h * 60 + m);
                }
            }
        }
        if (e.contains("source") && e.at("source").is_object()) {
            const auto& src = e.at("source");
            edge.source_type = src.value("type", std::string("guess"));
            edge.source_updated_at = src.value("updated_at", std::string());
        }
        if (!g.has(edge.from) || !g.has(edge.to)) {
            err = "边引用了不存在的节点: " + edge.from + " -> " + edge.to;
            return false;
        }
        g.edges.push_back(edge);
    }
    return true;
}

}  // namespace wut
