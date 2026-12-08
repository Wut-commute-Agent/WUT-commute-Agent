#include "planner.hpp"

#include <cstddef>
#include <functional>
#include <queue>
#include <string>
#include <utility>
#include <vector>

#include "graph.hpp"
#include "time_util.hpp"

namespace wut {
namespace {

int conf_level(const std::string& c) {
    if (c == "L3") return 3;
    if (c == "L2") return 2;
    if (c == "L1") return 1;
    if (c == "L0") return 0;
    return -1;
}

// 整体置信度取最差的一段（木桶原则，见设计文档 §2.5）。
std::string worst_conf(const std::vector<std::string>& cs) {
    std::string worst = "L3";
    for (const auto& c : cs) {
        if (conf_level(c) < conf_level(worst)) worst = c;
    }
    return worst;
}

Json make_error(const std::string& status, const std::string& code,
                const std::string& message, const std::string& hint) {
    Json j;
    j["status"] = status;
    j["generated_at"] = format_iso(now_minutes());
    Json e;
    e["code"] = code;
    e["message"] = message;
    if (!hint.empty()) e["hint"] = hint;
    j["error"] = e;
    return j;
}

struct SearchResult {
    bool found = false;
    std::vector<std::size_t> edge_seq;
    int total_minutes = 0;
    double total_meters = 0.0;
};

// 第一阶段：单目标最短路（只走步行边）。
// 时间依赖 + 多目标 Pareto 在 M3 替换本函数，签名保持不变。
SearchResult dijkstra(const Graph& g, const std::string& origin, const std::string& target) {
    std::unordered_map<std::string, std::vector<std::size_t>> adj;
    for (std::size_t i = 0; i < g.edges.size(); ++i) {
        if (!g.edges[i].walkable) continue;
        adj[g.edges[i].from].push_back(i);
    }

    using Item = std::pair<int, std::string>;
    std::priority_queue<Item, std::vector<Item>, std::greater<Item>> pq;
    std::unordered_map<std::string, int> dist;
    std::unordered_map<std::string, std::size_t> prev_edge;

    dist[origin] = 0;
    pq.push(Item{0, origin});

    while (!pq.empty()) {
        const Item cur = pq.top();
        pq.pop();
        const int d = cur.first;
        const std::string u = cur.second;

        const auto it = dist.find(u);
        if (it != dist.end() && d > it->second) continue;
        if (u == target) break;

        const auto ita = adj.find(u);
        if (ita == adj.end()) continue;
        for (const auto ei : ita->second) {
            const Edge& e = g.edges[ei];
            const int nd = d + e.minutes;
            const auto itd = dist.find(e.to);
            if (itd == dist.end() || nd < itd->second) {
                dist[e.to] = nd;
                prev_edge[e.to] = ei;
                pq.push(Item{nd, e.to});
            }
        }
    }

    SearchResult r;
    const auto reach = dist.find(target);
    if (reach == dist.end()) return r;

    std::vector<std::size_t> rev;
    std::string cur = target;
    while (cur != origin) {
        const auto it = prev_edge.find(cur);
        if (it == prev_edge.end()) return r;
        rev.push_back(it->second);
        cur = g.edges[it->second].from;
    }
    r.found = true;
    r.edge_seq.assign(rev.rbegin(), rev.rend());
    r.total_minutes = reach->second;
    for (const auto ei : r.edge_seq) r.total_meters += g.edges[ei].distance_m;
    return r;
}

}  // namespace

std::string error_response(const std::string& status, const std::string& code,
                           const std::string& message, const std::string& hint) {
    return make_error(status, code, message, hint).dump(2);
}

std::string run(const Json& req, const std::string& graph_path) {
    if (!req.is_object()) {
        return make_error("INVALID_REQUEST", "BAD_REQUEST", "请求必须是 JSON 对象", "").dump(2);
    }
    for (const char* key : {"origin", "destination", "time"}) {
        if (!req.contains(key) || !req.at(key).is_object()) {
            return make_error("INVALID_REQUEST", "BAD_REQUEST",
                              std::string("缺少必填字段或类型错误: ") + key, "").dump(2);
        }
    }

    const Json& o = req.at("origin");
    const Json& d = req.at("destination");
    if (!o.contains("node_id") || !o.at("node_id").is_string()) {
        return make_error("INVALID_REQUEST", "BAD_REQUEST", "origin.node_id 缺失或类型错误", "").dump(2);
    }
    if (!d.contains("node_id") || !d.at("node_id").is_string()) {
        return make_error("INVALID_REQUEST", "BAD_REQUEST", "destination.node_id 缺失或类型错误", "").dump(2);
    }
    const std::string origin_id = o.at("node_id").get<std::string>();
    const std::string target_id = d.at("node_id").get<std::string>();
    if (origin_id == target_id) {
        return make_error("INVALID_REQUEST", "BAD_REQUEST", "起点与终点相同", "").dump(2);
    }

    const Json& t = req.at("time");
    const std::string mode = t.value("mode", std::string("depart_now"));
    const Minutes now = now_minutes();
    Minutes start = now;
    Minutes deadline = 0;
    bool has_deadline = false;

    if (mode == "depart_now") {
        start = now;
    } else if (mode == "depart_at" || mode == "arrive_by") {
        if (!t.contains("value") || !t.at("value").is_string()) {
            return make_error("INVALID_REQUEST", "BAD_REQUEST",
                              "depart_at / arrive_by 必须提供 time.value", "").dump(2);
        }
        const auto parsed = parse_iso(t.at("value").get<std::string>());
        if (!parsed.has_value()) {
            return make_error("INVALID_REQUEST", "BAD_REQUEST",
                              "time.value 不是合法的 ISO 8601 时间", "").dump(2);
        }
        if (mode == "depart_at") {
            start = *parsed;
        } else {
            deadline = *parsed;
            has_deadline = true;
        }
    } else {
        return make_error("INVALID_REQUEST", "BAD_REQUEST",
                          "time.mode 必须是 depart_now / depart_at / arrive_by", "").dump(2);
    }

    if (has_deadline && deadline < now) {
        return make_error("INVALID_REQUEST", "BAD_REQUEST",
                          "最晚到达时间已过去", "是否指明天？").dump(2);
    }
    if (!has_deadline && start > now + 1440) {
        return make_error("INVALID_REQUEST", "BAD_REQUEST",
                          "仅支持 24 小时内的出发时刻", "").dump(2);
    }

    Graph g;
    std::string gerr;
    if (!load_graph(graph_path, g, gerr)) {
        return make_error("PLANNER_ERROR", "PLANNER_ERROR", gerr, "").dump(2);
    }
    if (!g.has(origin_id) || !g.has(target_id)) {
        return make_error("NO_ROUTE", "NO_EDGE", "起点或终点不在节点表中",
                          "请核对 node_id，可用节点见 data/graph.sample.json").dump(2);
    }

    const SearchResult sr = dijkstra(g, origin_id, target_id);
    if (!sr.found) {
        return make_error("NO_ROUTE", "NO_EDGE", "两点之间没有可步行路线", "").dump(2);
    }

    const int safety_buffer = 3;  // 分钟，后续移到配置
    Minutes depart = 0;
    Minutes arrive = 0;
    std::string level;
    double probability = 0.0;

    if (!has_deadline) {
        depart = start;
        arrive = depart + sr.total_minutes;
        level = "safe";
        probability = 0.9;
    } else {
        const Minutes latest = deadline - sr.total_minutes - safety_buffer;
        if (latest >= now) {
            depart = latest;
            arrive = deadline - safety_buffer;
            level = "safe";
            probability = 0.9;
        } else {
            depart = now;
            arrive = depart + sr.total_minutes;
            if (arrive <= deadline) {
                level = "tight";
                probability = 0.6;
            } else {
                level = "late";
                probability = 0.0;
            }
        }
    }

    Json journey;
    journey["journey_id"] = "j-001";
    journey["label"] = (level == "late") ? "fastest" : "recommended";

    Json summary;
    summary["depart_at"] = format_iso(depart);
    summary["arrive_at"] = format_iso(arrive);
    summary["total_minutes"] = sr.total_minutes;
    summary["walk_meters"] = static_cast<long long>(sr.total_meters + 0.5);
    summary["walk_minutes"] = sr.total_minutes;
    summary["transfers"] = 0;
    summary["cost_cny"] = 0;
    journey["summary"] = summary;

    Json on_time;
    on_time["probability"] = probability;
    on_time["level"] = level;
    if (has_deadline) {
        on_time["deadline"] = format_iso(deadline);
        if (level == "late") {
            on_time["latest_depart_at"] = nullptr;
        } else {
            on_time["latest_depart_at"] = format_iso(deadline - sr.total_minutes - safety_buffer);
        }
    } else {
        on_time["deadline"] = nullptr;
        on_time["latest_depart_at"] = nullptr;
    }
    on_time["assumptions"] = Json::array({
        "原型阶段：步行耗时取自图数据中的静态值",
        "准时概率为占位值，未按设计文档 §5 的分布模型计算",
        "未计入候车、排队、找车与雨天减速"
    });
    journey["on_time"] = on_time;

    Json legs = Json::array();
    std::vector<std::string> confidences;
    Minutes cursor = depart;
    for (const auto ei : sr.edge_seq) {
        const Edge& e = g.edges[ei];
        Json from;
        from["node_id"] = e.from;
        from["name"] = g.node(e.from).name;
        Json to;
        to["node_id"] = e.to;
        to["name"] = g.node(e.to).name;

        Json leg;
        leg["mode"] = "walk";
        leg["from"] = from;
        leg["to"] = to;
        leg["start_at"] = format_iso(cursor);
        cursor += e.minutes;
        leg["end_at"] = format_iso(cursor);
        leg["minutes"] = e.minutes;
        leg["distance_m"] = static_cast<long long>(e.distance_m + 0.5);
        leg["confidence"] = e.confidence;

        Json src;
        src["type"] = e.source_type;
        src["updated_at"] = e.source_updated_at.empty() ? format_iso(now) : e.source_updated_at;
        leg["source"] = src;
        leg["notes"] = "";

        legs.push_back(leg);
        confidences.push_back(e.confidence);
    }
    journey["legs"] = legs;
    journey["confidence"] = worst_conf(confidences);
    journey["unverified_conditions"] = Json::array();

    Json out;
    out["generated_at"] = format_iso(now);

    if (level == "late") {
        out["status"] = "NO_ROUTE";
        Json err;
        err["code"] = "DEADLINE_INFEASIBLE";
        err["message"] = "最快 " + format_iso(arrive) + " 到达，将迟到约 "
                       + std::to_string(static_cast<long long>(arrive - deadline)) + " 分钟";
        err["hint"] = "可考虑提前出发或改用其他交通方式";
        out["error"] = err;
        out["fastest_partial"] = journey;
    } else {
        out["status"] = "OK";
        out["journeys"] = Json::array({journey});
    }

    Json fresh;
    fresh["graph_version"] = g.version;
    fresh["realtime_available"] = false;
    if (!g.updated_at.empty()) fresh["graph_updated_at"] = g.updated_at;
    out["data_freshness"] = fresh;

    out["warnings"] = Json::array({
        "原型阶段：仅实现步行方式，未接入班车与骑行",
        "结果不含实时数据"
    });
    return out.dump(2);
}

}  // namespace wut
