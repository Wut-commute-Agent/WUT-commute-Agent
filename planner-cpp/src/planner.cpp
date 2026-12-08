#include "planner.hpp"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <functional>
#include <map>
#include <queue>
#include <string>
#include <utility>
#include <vector>

#include "graph.hpp"
#include "time_util.hpp"

// v0.2：候选枚举（纯步行 + 叮叮车）+ 解析准时概率模型（设计文档 §5.2）。
// 与 tools/planner_reference.py 保持同一份语义，用 tools/verify_planner_consistency.py 逐字段比对。

namespace wut {
namespace {

constexpr double kSafeThreshold = 0.90;
constexpr double kTightThreshold = 0.50;
constexpr int kSafetyBuffer = 3;          // 分钟
constexpr double kLineReliability = 0.95; // 班车准点率假设（未观测）
constexpr double kSigmaDivisor = 1.28;    // (p90-p50)/1.28 ≈ σ

int conf_level(const std::string& c) {
    if (c == "L3") return 3;
    if (c == "L2") return 2;
    if (c == "L1") return 1;
    if (c == "L0") return 0;
    return -1;
}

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

double normal_cdf(double x) {
    return 0.5 * (1.0 + std::erf(x / std::sqrt(2.0)));
}

std::string level_of(double p) {
    if (p >= kSafeThreshold) return "safe";
    if (p >= kTightThreshold) return "tight";
    return "late";
}

// ---------- 步行最短路（带 p90 与路径重建） ----------

struct WalkResult {
    bool reachable = false;
    int minutes = 0;
    double meters = 0.0;
    int p90 = 0;
    std::vector<std::size_t> edge_seq;
};

struct WalkDists {
    std::map<std::string, WalkResult> dist;
    std::map<std::string, std::size_t> prev;
};

WalkDists compute_walk(const Graph& g, const std::string& start) {
    WalkDists wd;
    WalkResult zero;
    zero.reachable = true;
    wd.dist[start] = zero;

    using Item = std::pair<int, std::string>;
    std::priority_queue<Item, std::vector<Item>, std::greater<Item>> pq;
    pq.push(Item{0, start});

    while (!pq.empty()) {
        const Item cur = pq.top();
        pq.pop();
        const int d = cur.first;
        const std::string u = cur.second;

        const auto it = wd.dist.find(u);
        if (it == wd.dist.end() || d > it->second.minutes) continue;

        for (std::size_t ei = 0; ei < g.edges.size(); ++ei) {
            const Edge& e = g.edges[ei];
            if (!e.walkable || e.from != u) continue;
            const int nd = d + e.minutes;
            const auto itd = wd.dist.find(e.to);
            if (itd == wd.dist.end() || nd < itd->second.minutes) {
                WalkResult r;
                r.reachable = true;
                r.minutes = nd;
                r.meters = it->second.meters + e.distance_m;
                r.p90 = it->second.p90 + e.p90_minutes;
                wd.dist[e.to] = r;
                wd.prev[e.to] = ei;
                pq.push(Item{nd, e.to});
            }
        }
    }

    // 路径重建（图很小，直接对每个可达点回溯）
    for (auto& kv : wd.dist) {
        const std::string& target = kv.first;
        std::vector<std::size_t> rev;
        std::string cur = target;
        while (cur != start) {
            const auto pit = wd.prev.find(cur);
            if (pit == wd.prev.end()) {
                rev.clear();
                break;
            }
            rev.push_back(pit->second);
            cur = g.edges[pit->second].from;
        }
        kv.second.edge_seq.assign(rev.rbegin(), rev.rend());
    }
    return wd;
}

// ---------- 候选 ----------

struct Candidate {
    std::string kind;  // "walk" | "bus"
    WalkResult w;      // walk 用
    std::size_t edge = 0;  // bus 用
    std::string s1, s2;
    WalkResult w1, w2;
    int ride = 0;
    int board = 0;
    std::vector<int> deps;
};

std::vector<Candidate> build_candidates(const Graph& g, const std::string& origin,
                                        const std::string& target) {
    std::vector<Candidate> out;
    const WalkDists w1 = compute_walk(g, origin);

    const auto it = w1.dist.find(target);
    if (it != w1.dist.end()) {
        Candidate c;
        c.kind = "walk";
        c.w = it->second;
        out.push_back(c);
    }

    for (std::size_t ei = 0; ei < g.edges.size(); ++ei) {
        const Edge& e = g.edges[ei];
        if (e.mode_hint != "campus_bus") continue;
        const auto sit = w1.dist.find(e.from);
        if (sit == w1.dist.end()) continue;
        const WalkDists w2 = compute_walk(g, e.to);
        const auto tit = w2.dist.find(target);
        if (tit == w2.dist.end()) continue;

        Candidate c;
        c.kind = "bus";
        c.edge = ei;
        c.s1 = e.from;
        c.s2 = e.to;
        c.w1 = sit->second;
        c.w2 = tit->second;
        c.ride = e.ride_minutes > 0 ? e.ride_minutes : e.minutes;
        c.board = e.board_buffer;
        c.deps = e.departures;
        out.push_back(c);
    }
    return out;
}

// ---------- 准时概率（设计文档 §5.2） ----------

double walk_ontime(const Candidate& c, Minutes depart, Minutes deadline) {
    const double mu = static_cast<double>(c.w.minutes);
    const double sigma = std::max((static_cast<double>(c.w.p90) - mu) / kSigmaDivisor, 0.0);
    if (sigma <= 0.0) {
        return (depart + c.w.minutes <= deadline) ? 1.0 : 0.0;
    }
    return normal_cdf(static_cast<double>(deadline - depart - c.w.minutes) / sigma);
}

double catch_cdf(double sigma1, double mu1, double x) {
    if (x <= -1e12) return 0.0;
    return normal_cdf((x - mu1) / sigma1);
}

// 把"当日分钟数"的班次映射到 ref 所在那一天的绝对分钟（+08:00 无夏令时）。
Minutes day_start_utc(Minutes ref) {
    const Minutes local = ref + 8 * 60;
    return (local / 1440) * 1440 - 8 * 60;
}

std::vector<Minutes> abs_deps(const std::vector<int>& deps, Minutes ref) {
    const Minutes ds = day_start_utc(ref);
    std::vector<Minutes> out;
    out.reserve(deps.size());
    for (const int d : deps) out.push_back(ds + d);
    return out;
}

double bus_ontime(const Candidate& c, Minutes depart, Minutes deadline) {
    const double mu1 = static_cast<double>(c.w1.minutes);
    const double mu2 = static_cast<double>(c.w2.minutes);
    const double sigma1 = std::max(
        (static_cast<double>(c.w1.p90) - mu1) / kSigmaDivisor, 0.5);

    std::vector<Minutes> making;
    const std::vector<Minutes> ads = abs_deps(c.deps, depart);
    for (const Minutes d : ads) {
        if (d + c.ride + static_cast<int>(mu2) <= deadline) making.push_back(d);
    }
    if (making.empty()) return 0.0;

    double prob = 0.0;
    double prev = -1e18;
    for (const Minutes d : making) {
        const double cur = catch_cdf(sigma1, mu1,
                                     static_cast<double>(d) - c.board - depart);
        const double prv = catch_cdf(sigma1, mu1, prev - c.board - depart);
        prob += std::max(cur - prv, 0.0);
        prev = static_cast<double>(d);
    }
    return std::min(prob * kLineReliability, 1.0);
}

Minutes walk_leave_by(const Candidate& c, Minutes deadline) {
    return deadline - c.w.p90 - kSafetyBuffer;
}

int bus_leave_by(const Candidate& c, Minutes deadline) {
    std::vector<Minutes> making;
    const std::vector<Minutes> ads = abs_deps(c.deps, deadline);
    for (const Minutes d : ads) {
        if (d + c.ride + c.w2.minutes <= deadline) making.push_back(d);
    }
    if (making.empty()) return -1;
    int best = 0;
    bool any = false;
    for (const Minutes d : making) {
        const int v = static_cast<int>(d - c.board - c.w1.p90 - kSafetyBuffer);
        if (!any || v > best) {
            best = v;
            any = true;
        }
    }
    return any ? best : -1;
}

std::pair<Minutes, int> bus_pick_trip(const Candidate& c, Minutes depart,
                                      bool has_deadline, Minutes deadline) {
    const Minutes ready = depart + c.w1.minutes;
    const std::vector<Minutes> ads = abs_deps(c.deps, depart);
    for (const Minutes d : ads) {
        if (d - c.board < ready) continue;
        if (!has_deadline || d + c.ride + c.w2.minutes <= deadline) {
            return std::make_pair(d, 0);
        }
    }
    std::vector<Minutes> future;
    for (const Minutes d : ads) {
        if (d - c.board >= ready) future.push_back(d);
    }
    if (!future.empty()) return std::make_pair(future[0], 0);
    return std::make_pair(ads.back(), 1);
}

// ---------- 响应组装 ----------

struct LegsOut {
    Json legs;
    Minutes cursor;
    std::vector<std::string> confs;
};

LegsOut legs_from_edges(const Graph& g, const std::vector<std::size_t>& seq,
                        Minutes cursor, Minutes now) {
    Json legs = Json::array();
    std::vector<std::string> confs;
    for (const auto ei : seq) {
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
        leg["notes"] = e.note;

        legs.push_back(leg);
        confs.push_back(e.confidence);
    }
    LegsOut out;
    out.legs = legs;
    out.cursor = cursor;
    out.confs = confs;
    return out;
}

struct BuiltJourney {
    Json journey;
    Minutes arrive;
    long long walk_m;
};

BuiltJourney build_journey(const Graph& g, const Candidate& c, Minutes depart,
                           bool has_deadline, Minutes deadline,
                           double probability, const std::string& level) {
    const Minutes now = now_minutes();
    Json legs = Json::array();
    std::vector<std::string> confs;
    double walk_m = 0.0;
    Minutes cursor = depart;

    if (c.kind == "walk") {
        LegsOut lo = legs_from_edges(g, c.w.edge_seq, cursor, now);
        legs = lo.legs;
        cursor = lo.cursor;
        confs = lo.confs;
        walk_m = c.w.meters;
    } else {
        const Edge& e = g.edges[c.edge];

        LegsOut lo1 = legs_from_edges(g, c.w1.edge_seq, cursor, now);
        legs = lo1.legs;
        cursor = lo1.cursor;
        confs.insert(confs.end(), lo1.confs.begin(), lo1.confs.end());

        const auto trip = bus_pick_trip(c, depart, has_deadline, deadline);
        const Minutes dep_trip = trip.first;
        const int wait_min = std::max(static_cast<int>(dep_trip - cursor), 0);

        Json wait_leg;
        wait_leg["mode"] = "wait";
        wait_leg["from"] = Json{{"node_id", c.s1}, {"name", g.node(c.s1).name}};
        wait_leg["to"] = Json{{"node_id", c.s1}, {"name", g.node(c.s1).name}};
        wait_leg["start_at"] = format_iso(cursor);
        cursor += wait_min;
        wait_leg["end_at"] = format_iso(cursor);
        wait_leg["minutes"] = wait_min;
        wait_leg["distance_m"] = 0;
        wait_leg["confidence"] = e.confidence;

        Json src;
        src["type"] = e.source_type;
        src["updated_at"] = e.source_updated_at.empty() ? format_iso(now) : e.source_updated_at;
        wait_leg["source"] = src;
        wait_leg["notes"] = "按表列班次等待";
        legs.push_back(wait_leg);
        confs.push_back(e.confidence);

        Json bus_leg;
        bus_leg["mode"] = "campus_bus";
        bus_leg["from"] = Json{{"node_id", c.s1}, {"name", g.node(c.s1).name}};
        bus_leg["to"] = Json{{"node_id", c.s2}, {"name", g.node(c.s2).name}};
        bus_leg["start_at"] = format_iso(cursor);
        cursor += c.ride;
        bus_leg["end_at"] = format_iso(cursor);
        bus_leg["minutes"] = c.ride;
        bus_leg["distance_m"] = 0;
        bus_leg["confidence"] = e.confidence;
        bus_leg["source"] = src;
        bus_leg["notes"] = e.note.empty() ? "叮叮车" : e.note;
        legs.push_back(bus_leg);
        confs.push_back(e.confidence);

        LegsOut lo2 = legs_from_edges(g, c.w2.edge_seq, cursor, now);
        for (const auto& l : lo2.legs) legs.push_back(l);
        cursor = lo2.cursor;
        confs.insert(confs.end(), lo2.confs.begin(), lo2.confs.end());
        walk_m = c.w1.meters + c.w2.meters;
    }

    int walk_minutes_sum = 0;
    for (const auto& l : legs) {
        if (l.value("mode", std::string()) == "walk") {
            walk_minutes_sum += l.value("minutes", 0);
        }
    }

    Json journey;
    journey["journey_id"] = "j-001";
    journey["label"] = (level == "late") ? "fastest" : "recommended";

    Json summary;
    summary["depart_at"] = format_iso(depart);
    summary["arrive_at"] = format_iso(cursor);
    summary["total_minutes"] = static_cast<int>(cursor - depart);
    summary["walk_meters"] = static_cast<long long>(walk_m + 0.5);
    summary["walk_minutes"] = walk_minutes_sum;
    summary["transfers"] = 0;
    summary["cost_cny"] = 0;
    journey["summary"] = summary;

    Json on_time;
    on_time["probability"] = std::round(probability * 1000.0) / 1000.0;
    on_time["level"] = level;
    if (has_deadline) {
        on_time["deadline"] = format_iso(deadline);
        const int lb = (c.kind == "walk") ? static_cast<int>(walk_leave_by(c, deadline))
                                          : bus_leave_by(c, deadline);
        if (lb >= 0 && level != "late") {
            on_time["latest_depart_at"] = format_iso(static_cast<Minutes>(lb));
        } else {
            on_time["latest_depart_at"] = nullptr;
        }
    } else {
        on_time["deadline"] = nullptr;
        on_time["latest_depart_at"] = nullptr;
    }
    on_time["assumptions"] = Json::array({
        "步行耗时按 p50 估算，σ 由 p90 反推",
        "叮叮车按表列班次（占位假设，待实测），线路准点率按 0.95 假设",
        "未计入排队、找车与雨天减速"
    });
    journey["on_time"] = on_time;

    journey["legs"] = legs;
    journey["confidence"] = worst_conf(confs);
    if (c.kind == "walk") {
        journey["unverified_conditions"] = Json::array();
    } else {
        journey["unverified_conditions"] =
            Json::array({"叮叮车班次为占位假设，未核实；若实际班次不同，结论会变"});
    }

    BuiltJourney out;
    out.journey = journey;
    out.arrive = cursor;
    out.walk_m = static_cast<long long>(walk_m + 0.5);
    return out;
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
        return make_error("INVALID_REQUEST", "BAD_REQUEST",
                          "origin.node_id 缺失或类型错误", "").dump(2);
    }
    if (!d.contains("node_id") || !d.at("node_id").is_string()) {
        return make_error("INVALID_REQUEST", "BAD_REQUEST",
                          "destination.node_id 缺失或类型错误", "").dump(2);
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
                          "请核对 node_id").dump(2);
    }

    const std::vector<Candidate> cands = build_candidates(g, origin_id, target_id);
    if (cands.empty()) {
        return make_error("NO_ROUTE", "NO_EDGE", "两点之间没有可行路线", "").dump(2);
    }

    std::string pref;
    if (req.contains("preferences") && req.at("preferences").is_array()
        && !req.at("preferences").empty() && req.at("preferences")[0].is_string()) {
        pref = req.at("preferences")[0].get<std::string>();
    }

    struct Scored {
        const Candidate* cand;
        double p;
        std::string level;
        Minutes arrive;
        long long walk_m;
    };

    std::vector<Scored> scored;
    scored.reserve(cands.size());
    for (const auto& c : cands) {
        double p = 1.0;
        if (has_deadline) {
            p = (c.kind == "walk") ? walk_ontime(c, start, deadline)
                                   : bus_ontime(c, start, deadline);
        }
        const std::string lvl = level_of(p);
        const BuiltJourney bj = build_journey(g, c, start, has_deadline, deadline, p, lvl);
        Scored s;
        s.cand = &c;
        s.p = p;
        s.level = lvl;
        s.arrive = bj.arrive;
        s.walk_m = bj.walk_m;
        scored.push_back(s);
    }

    std::vector<Scored> pool;
    if (has_deadline) {
        for (const auto& s : scored) {
            if (s.p >= kSafeThreshold) pool.push_back(s);
        }
        if (pool.empty()) pool = scored;
    } else {
        pool = scored;
    }

    const auto best = std::min_element(
        pool.begin(), pool.end(),
        [&pref](const Scored& a, const Scored& b) {
            if (pref == "least_walk") {
                if (a.walk_m != b.walk_m) return a.walk_m < b.walk_m;
                return a.arrive < b.arrive;
            }
            return a.arrive < b.arrive;
        });

    const Candidate& chosen = *best->cand;
    const std::string level = best->level;
    const double p = best->p;

    Minutes depart = start;
    if (has_deadline && level != "safe") {
        depart = start;
    } else if (has_deadline) {
        const int lb = (chosen.kind == "walk") ? static_cast<int>(walk_leave_by(chosen, deadline))
                                               : bus_leave_by(chosen, deadline);
        if (lb >= 0) depart = static_cast<Minutes>(lb);
    }

    const BuiltJourney final_bj =
        build_journey(g, chosen, depart, has_deadline, deadline, p, level);
    const Json& journey = final_bj.journey;
    const Minutes arrive = final_bj.arrive;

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
        "叮叮车班次为占位假设，未核实",
        "结果不含实时数据"
    });
    return out.dump(2);
}

}  // namespace wut
