#pragma once
// 图模型与加载（campus-mm-0.3：nodes / walk_edges / bus_rides）。
// 只依赖 nlohmann/json + 标准库；图整份读入内存（约 40 节点 / 1560 步行边 / 41 班次，很小）。

#include <cmath>
#include <cstddef>
#include <fstream>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

#include <nlohmann/json.hpp>

namespace wut {

using Json = nlohmann::json;

struct Step {
    int index = 0;
    std::string turn;
    std::string direction;
    std::string road_name;
    std::string instruction;
    double distance_m = 0.0;
    double minutes = 0.0;  // 基础分钟（天气折算前）
};

struct WalkEdge {
    std::string from;
    std::string to;
    double distance_m = 0.0;
    double minutes = 0.0;      // 基础分钟（steps 为空时的回退；正常用 steps 求和）
    double p90_minutes = 0.0;  // 基础 p90
    std::vector<Step> steps;
    std::vector<std::vector<double>> geometry;  // [[lon, lat], ...]
    std::string confidence = "L-1";
    std::string source_type = "unknown";
    std::string source_updated_at;
    std::string note;
};

struct BusRide {
    std::string from;
    std::string to;
    std::string line_id;
    std::string line_name;
    std::string vehicle;
    std::string direction;
    std::vector<int> departures;   // 当日分钟数（升序）
    int ride_minutes = 0;
    int board_buffer = 3;
    std::vector<int> service_days;  // ISO 星期 1..7；空 = 每天
    std::vector<std::string> stops;
    std::string confidence = "L0";
    std::string source_type = "unknown";
    std::string source_updated_at;
    std::string note;
};

struct Node {
    std::string id;
    std::string name;
    std::string short_name;
    std::string type;
    std::string campus;
    bool has_lonlat = false;
    double lon = 0.0;
    double lat = 0.0;

    // 展示名：统一 short_name（没有则 name）。
    const std::string& display_name() const {
        return short_name.empty() ? name : short_name;
    }
};

struct Graph {
    std::string version = "unknown";
    std::string updated_at;
    std::vector<Node> nodes;
    std::unordered_map<std::string, std::size_t> node_index;
    std::vector<WalkEdge> walk_edges;
    std::vector<BusRide> bus_rides;
    // 每个节点的出边下标（按 walk_edges 原始顺序），Dijkstra 用。
    std::unordered_map<std::string, std::vector<std::size_t>> out_edges;
    // 站点全名 -> short_name（把 bus_rides[].stops 映射成展示名；找不到就原样保留）。
    std::unordered_map<std::string, std::string> stop_display;

    bool has(const std::string& id) const {
        return node_index.find(id) != node_index.end();
    }
    const Node& node(const std::string& id) const {
        return nodes[node_index.at(id)];
    }
    std::string display(const std::string& id) const {
        const auto it = node_index.find(id);
        if (it == node_index.end()) return id;
        return nodes[it->second].display_name();
    }
};

namespace detail {

inline bool json_str(const Json& j, const char* key, std::string& out) {
    if (!j.is_object()) return false;
    const auto it = j.find(key);
    if (it == j.end() || !it->is_string()) return false;
    out = it->get<std::string>();
    return true;
}

inline std::string get_str(const Json& j, const char* key, const std::string& def = "") {
    std::string out;
    return json_str(j, key, out) ? out : def;
}

inline bool json_num(const Json& j, const char* key, double& out) {
    if (!j.is_object()) return false;
    const auto it = j.find(key);
    if (it == j.end() || !it->is_number()) return false;
    out = it->get<double>();
    return true;
}

inline double get_num(const Json& j, const char* key, double def = 0.0) {
    double out = 0.0;
    return json_num(j, key, out) ? out : def;
}

}  // namespace detail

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
    try {
        if (!j.is_object()) {
            err = "图数据必须是 JSON 对象";
            return false;
        }
        if (!j.contains("nodes") || !j.at("nodes").is_array()) {
            err = "图数据缺少 nodes 数组";
            return false;
        }
        if (!j.contains("walk_edges") || !j.at("walk_edges").is_array()) {
            err = "图数据缺少 walk_edges 数组";
            return false;
        }

        g.version = detail::get_str(j, "version", "unknown");
        g.updated_at = detail::get_str(j, "updated_at");

        for (const auto& n : j.at("nodes")) {
            if (!n.is_object()) {
                err = "nodes 中存在非对象元素";
                return false;
            }
            Node node;
            node.id = detail::get_str(n, "id");
            node.name = detail::get_str(n, "name");
            node.short_name = detail::get_str(n, "short_name");
            node.type = detail::get_str(n, "type");
            node.campus = detail::get_str(n, "campus");
            if (node.id.empty()) {
                err = "存在 id 为空的节点";
                return false;
            }
            if (node.name.empty()) node.name = node.id;
            double lon = 0.0, lat = 0.0;
            if (detail::json_num(n, "lon", lon) && detail::json_num(n, "lat", lat)) {
                node.has_lonlat = true;
                node.lon = lon;
                node.lat = lat;
            }
            if (g.node_index.count(node.id) != 0) {
                err = "节点 id 重复: " + node.id;
                return false;
            }
            g.node_index[node.id] = g.nodes.size();
            g.nodes.push_back(node);
        }

        // 站点全名 -> 展示名映射（bus stops 用）。
        for (const auto& n : g.nodes) {
            if (!n.name.empty()) g.stop_display[n.name] = n.display_name();
            if (!n.short_name.empty()) g.stop_display[n.short_name] = n.display_name();
            g.stop_display[n.id] = n.display_name();
        }

        for (const auto& e : j.at("walk_edges")) {
            if (!e.is_object()) {
                err = "walk_edges 中存在非对象元素";
                return false;
            }
            WalkEdge edge;
            edge.from = detail::get_str(e, "from");
            edge.to = detail::get_str(e, "to");
            edge.distance_m = detail::get_num(e, "distance_m", 0.0);
            edge.minutes = detail::get_num(e, "minutes", 0.0);
            edge.p90_minutes = detail::get_num(e, "p90_minutes", edge.minutes);
            edge.confidence = detail::get_str(e, "confidence", "L-1");
            edge.note = detail::get_str(e, "note");
            if (e.contains("source") && e.at("source").is_object()) {
                const auto& src = e.at("source");
                edge.source_type = detail::get_str(src, "type", "unknown");
                edge.source_updated_at = detail::get_str(src, "updated_at");
            }
            if (e.contains("steps") && e.at("steps").is_array()) {
                std::size_t k = 0;
                for (const auto& s : e.at("steps")) {
                    ++k;
                    if (!s.is_object()) continue;
                    Step st;
                    double idx = 0.0;
                    st.index = detail::json_num(s, "index", idx)
                                   ? static_cast<int>(std::llround(idx))
                                   : static_cast<int>(k);
                    st.turn = detail::get_str(s, "turn");
                    st.direction = detail::get_str(s, "direction");
                    st.road_name = detail::get_str(s, "road_name");
                    st.instruction = detail::get_str(s, "instruction");
                    st.distance_m = detail::get_num(s, "distance_m", 0.0);
                    st.minutes = detail::get_num(s, "minutes", 0.0);
                    edge.steps.push_back(st);
                }
            }
            if (e.contains("geometry") && e.at("geometry").is_array()) {
                for (const auto& p : e.at("geometry")) {
                    if (!p.is_array() || p.size() < 2 || !p[0].is_number() || !p[1].is_number()) {
                        continue;
                    }
                    edge.geometry.push_back({p[0].get<double>(), p[1].get<double>()});
                }
            }
            if (!g.has(edge.from) || !g.has(edge.to)) {
                err = "walk_edges 引用了不存在的节点: " + edge.from + " -> " + edge.to;
                return false;
            }
            const std::size_t ei = g.walk_edges.size();
            g.walk_edges.push_back(edge);
            g.out_edges[edge.from].push_back(ei);
        }

        if (j.contains("bus_rides")) {
            if (!j.at("bus_rides").is_array()) {
                err = "bus_rides 必须是数组";
                return false;
            }
            for (const auto& b : j.at("bus_rides")) {
                if (!b.is_object()) {
                    err = "bus_rides 中存在非对象元素";
                    return false;
                }
                BusRide ride;
                ride.from = detail::get_str(b, "from");
                ride.to = detail::get_str(b, "to");
                ride.line_id = detail::get_str(b, "line_id");
                ride.line_name = detail::get_str(b, "line_name");
                ride.vehicle = detail::get_str(b, "vehicle");
                ride.direction = detail::get_str(b, "direction");
                ride.ride_minutes = static_cast<int>(std::llround(detail::get_num(b, "ride_minutes", 0.0)));
                if (ride.ride_minutes < 0) ride.ride_minutes = 0;
                ride.board_buffer = static_cast<int>(
                    std::llround(detail::get_num(b, "board_buffer_minutes", 3.0)));
                if (ride.board_buffer < 0) ride.board_buffer = 0;
                ride.confidence = detail::get_str(b, "confidence", "L0");
                ride.note = detail::get_str(b, "note");
                if (b.contains("departures") && b.at("departures").is_array()) {
                    for (const auto& s : b.at("departures")) {
                        if (!s.is_string()) continue;
                        const std::string t = s.get<std::string>();
                        int h = 0, m = 0;
                        const std::size_t colon = t.find(':');
                        if (colon == std::string::npos) continue;
                        bool ok = true;
                        try {
                            std::size_t used = 0;
                            h = std::stoi(t.substr(0, colon), &used);
                            if (used != colon) ok = false;
                            m = std::stoi(t.substr(colon + 1), &used);
                            if (used != t.size() - colon - 1) ok = false;
                        } catch (const std::exception&) {
                            ok = false;
                        }
                        if (!ok || h < 0 || h > 47 || m < 0 || m > 59) continue;
                        ride.departures.push_back(h * 60 + m);
                    }
                    std::sort(ride.departures.begin(), ride.departures.end());
                }
                if (b.contains("service_days") && b.at("service_days").is_array()) {
                    for (const auto& s : b.at("service_days")) {
                        if (!s.is_number()) continue;
                        const int day = static_cast<int>(std::llround(s.get<double>()));
                        if (day >= 1 && day <= 7) ride.service_days.push_back(day);
                    }
                }
                if (b.contains("stops") && b.at("stops").is_array()) {
                    for (const auto& s : b.at("stops")) {
                        if (!s.is_string()) continue;
                        const std::string raw = s.get<std::string>();
                        const auto it = g.stop_display.find(raw);
                        ride.stops.push_back(it == g.stop_display.end() ? raw : it->second);
                    }
                }
                if (b.contains("source") && b.at("source").is_object()) {
                    const auto& src = b.at("source");
                    ride.source_type = detail::get_str(src, "type", "unknown");
                    ride.source_updated_at = detail::get_str(src, "updated_at");
                }
                if (!g.has(ride.from) || !g.has(ride.to)) {
                    err = "bus_rides 引用了不存在的节点: " + ride.from + " -> " + ride.to;
                    return false;
                }
                g.bus_rides.push_back(ride);
            }
        }
    } catch (const std::exception& e) {
        err = std::string("图数据格式错误: ") + e.what();
        return false;
    }
    return true;
}

}  // namespace wut
