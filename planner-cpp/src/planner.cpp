#include "planner.hpp"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <map>
#include <queue>
#include <set>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include "graph.hpp"
#include "time_util.hpp"

// v0.3：campus-mm-0.3 三校区多候选 + 天气感知 + 导航 steps + 准时概率。
// 唯一依据：_work/UPGRADE_SPEC.md（§2–§4、§3）。
// 与 tools/planner_reference.py 同一份语义，用 tools/verify_planner_consistency.py 逐字段比对。

namespace wut {
namespace {

constexpr double kSafeThreshold = 0.90;
constexpr double kTightThreshold = 0.50;
constexpr int kSafetyBuffer = 3;           // 分钟
constexpr double kBaseReliability = 0.95;  // 基准准点率假设（未观测）
constexpr double kSigmaDivisor = 1.28;     // (p90-p50)/1.28 ≈ σ
constexpr std::int64_t kMaxWindowMinutes = 72 * 60;

// ---------- 数值/文本小工具 ----------

int int_half_up(double x) {
    return static_cast<int>(std::floor(x + 0.5));
}

double round_to(double x, double f) {
    return std::floor(x * f + 0.5) / f;
}

std::string fmt_num(double v) {
    char buf[64];
    std::snprintf(buf, sizeof buf, "%.10g", v);
    return std::string(buf);
}

// 展示用的倍率：固定两位小数（如 ×0.85 / ×0.95 / ×0.66），impacts 与 score.reasons 共用。
std::string fmt_factor(double v) {
    char buf[32];
    std::snprintf(buf, sizeof buf, "%.2f", v);
    return std::string(buf);
}

std::string zero3(int n) {
    char buf[16];
    std::snprintf(buf, sizeof buf, "j-%03d", n);
    return std::string(buf);
}

double normal_cdf(double x) {
    return 0.5 * (1.0 + std::erf(x / std::sqrt(2.0)));
}

std::string level_of(double p_out) {
    if (p_out >= kSafeThreshold) return "safe";
    if (p_out >= kTightThreshold) return "tight";
    return "late";
}

int conf_rank(const std::string& c) {
    if (c == "L3") return 3;
    if (c == "L2") return 2;
    if (c == "L1") return 1;
    if (c == "L0") return 0;
    return -1;
}

bool is_generic_road(const std::string& r) {
    return r == "校内步道" || r == "校内道路";
}

void push_dedupe_adjacent(std::vector<std::string>& v, const std::string& s) {
    if (s.empty()) return;
    if (v.empty() || v.back() != s) v.push_back(s);
}

void push_distinct(std::vector<std::string>& v, const std::string& s) {
    if (s.empty()) return;
    if (std::find(v.begin(), v.end(), s) == v.end()) v.push_back(s);
}

bool valid_condition(const std::string& c) {
    return c == "clear" || c == "cloudy" || c == "overcast" || c == "fog" || c == "drizzle"
        || c == "rain" || c == "heavy_rain" || c == "thunderstorm" || c == "snow";
}

std::string default_label(const std::string& c) {
    if (c == "clear") return "晴";
    if (c == "cloudy") return "多云";
    if (c == "overcast") return "阴";
    if (c == "fog") return "雾";
    if (c == "drizzle") return "毛毛雨";
    if (c == "rain") return "小雨";
    if (c == "heavy_rain") return "大雨";
    if (c == "thunderstorm") return "雷阵雨";
    if (c == "snow") return "小雪";
    return "晴";
}

// ---------- 错误响应 ----------

Json make_error(const std::string& status, const std::string& code,
                const std::string& message, const std::string& hint) {
    Json j;
    j["schema_version"] = "0.2";
    j["status"] = status;
    j["generated_at"] = format_iso(now_minutes());
    Json e;
    e["code"] = code;
    e["message"] = message;
    if (!hint.empty()) e["hint"] = hint;
    j["error"] = e;
    j["best_journey_id"] = nullptr;
    j["journeys"] = Json::array();
    return j;
}

// ---------- 天气折算（§4.2） ----------

struct WeatherDerived {
    bool provided = false;
    bool has_valid_at = false;
    std::string valid_at;
    std::string condition;  // 生效的 condition（未提供时为空；provided 时至少 "clear"）
    std::string label;
    double walk_factor = 1.0;
    int delay = 0;
    double reliability = kBaseReliability;
    double ww = 0.0;
    double ww_wait = 0.0;
    bool effective = false;  // provided 且确实产生了调整（factor!=1 或 delay>0 或 exposure>0）
    std::vector<std::string> impacts;
    bool has_source = false;
    std::string source;
};

int condition_delay(const std::string& c) {
    if (c == "rain") return 1;
    if (c == "fog") return 1;
    if (c == "heavy_rain" || c == "thunderstorm" || c == "snow") return 2;
    return 0;
}

double condition_walk_factor(const std::string& c) {
    if (c == "drizzle") return 0.93;
    if (c == "rain") return 0.85;
    if (c == "heavy_rain") return 0.75;
    if (c == "thunderstorm") return 0.70;
    if (c == "snow") return 0.75;
    if (c == "fog") return 0.90;
    return 1.0;
}

double condition_reliability_factor(const std::string& c) {
    if (c == "drizzle") return 0.98;
    if (c == "rain") return 0.97;
    if (c == "heavy_rain") return 0.95;
    if (c == "thunderstorm") return 0.95;
    if (c == "snow") return 0.95;
    if (c == "fog") return 0.96;
    return 1.0;
}

WeatherDerived derive_weather(const Json& req) {
    WeatherDerived wd;
    const bool has_weather_key = req.contains("weather") && req.at("weather").is_object();
    if (!has_weather_key) {
        wd.provided = false;
        wd.label = "未提供（按晴好天气）";
        wd.walk_factor = 1.0;
        wd.delay = 0;
        wd.reliability = kBaseReliability;
        wd.ww = 0.0;
        wd.ww_wait = 0.0;
        wd.effective = false;
        wd.impacts = {"未提供天气数据，按晴好天气估算"};
        return wd;
    }
    const Json& w = req.at("weather");
    wd.provided = true;
    {
        std::string s;
        if (detail::json_str(w, "valid_at", s) && !s.empty()) {
            wd.has_valid_at = true;
            wd.valid_at = s;
        }
    }
    {
        std::string s;
        if (detail::json_str(w, "source", s) && !s.empty()) {
            wd.has_source = true;
            wd.source = s;
        }
    }
    std::string cond = "clear";
    {
        std::string s;
        if (detail::json_str(w, "condition", s) && valid_condition(s)) cond = s;
    }
    wd.condition = cond;
    {
        std::string s;
        if (detail::json_str(w, "label", s) && !s.empty()) wd.label = s;
        else wd.label = default_label(cond);
    }

    double factor = condition_walk_factor(cond);
    double feels = 0.0;
    bool has_feels = false;
    {
        double v = 0.0;
        if (detail::json_num(w, "feels_like_c", v)) {
            feels = v;
            has_feels = true;
        } else if (detail::json_num(w, "temperature_c", v)) {
            feels = v;
            has_feels = true;
        }
    }
    if (has_feels && feels >= 33.0) factor *= 0.92;
    if (has_feels && feels <= 0.0) factor *= 0.95;
    double wind = 0.0;
    bool has_wind = false;
    {
        double v = 0.0;
        if (detail::json_num(w, "wind_speed_kmh", v)) {
            wind = v;
            has_wind = true;
        }
    }
    if (has_wind && wind >= 30.0) factor *= 0.95;

    const int delay = condition_delay(cond);
    const double reliability = kBaseReliability * condition_reliability_factor(cond);

    double ww = 0.0;
    double ww_wait = 0.0;
    if (cond == "drizzle") { ww = 0.4; ww_wait = 0.2; }
    else if (cond == "rain") { ww = 1.0; ww_wait = 0.5; }
    else if (cond == "heavy_rain") { ww = 2.0; ww_wait = 1.0; }
    else if (cond == "thunderstorm") { ww = 3.0; ww_wait = 1.5; }
    else if (cond == "snow") { ww = 1.5; ww_wait = 1.0; }
    else if (cond == "fog") { ww = 0.3; ww_wait = 0.2; }
    if (has_feels && feels >= 33.0) {
        ww += 0.6 + 0.1 * (feels - 33.0);
        ww_wait += 0.2;
    }
    if (has_feels && feels <= 2.0) {
        ww += 0.2;
        ww_wait += 0.3;
    }
    {
        double uv = 0.0;
        if (detail::json_num(w, "uv_index", uv) && uv >= 6.0) ww += 0.2;
    }
    if (has_wind && wind >= 30.0) {
        ww += 0.2;
        ww_wait += 0.3;
    }
    {
        double precip = 0.0;
        const bool dry_condition = (cond == "clear" || cond == "cloudy" || cond == "overcast");
        if (detail::json_num(w, "precipitation_probability", precip) && precip >= 60.0 && dry_condition) {
            ww += 0.3;
            ww_wait += 0.15;
        }
    }

    wd.walk_factor = factor;
    wd.delay = delay;
    wd.reliability = reliability;
    wd.ww = ww;
    wd.ww_wait = ww_wait;
    wd.effective = (factor != 1.0) || (delay > 0) || (ww > 0.0) || (ww_wait > 0.0);

    // 只要最终 walk_factor != 1.0 就输出降速（与 condition 无关：低温/高温/大风也会触发）。
    if (factor != 1.0) wd.impacts.push_back(wd.label + "：步行速度 ×" + fmt_factor(factor));
    if (delay > 0) {
        wd.impacts.push_back(wd.label + "：上车后乘车时间 +" + std::to_string(delay) + " 分钟");
    }
    if (ww + ww_wait > 0.0) wd.impacts.push_back(wd.label + "：步行/候车计入舒适度惩罚");
    if (wd.impacts.empty()) wd.impacts.push_back("无天气调整");
    return wd;
}

Json weather_json(const WeatherDerived& wd) {
    Json w;
    w["provided"] = wd.provided;
    w["valid_at"] = wd.has_valid_at ? Json(wd.valid_at) : Json(nullptr);
    w["condition"] = wd.provided ? Json(wd.condition) : Json(nullptr);
    w["label"] = wd.label;
    w["walk_speed_factor"] = wd.walk_factor;
    w["bus_ride_delay_minutes"] = wd.delay;
    w["bus_reliability"] = round_to(wd.reliability, 10000.0);
    w["exposure_weights"] = Json{{"walk", wd.ww}, {"wait", wd.ww_wait}};
    w["impacts"] = wd.impacts;
    return w;
}

// ---------- 天气折算后的步行图 ----------

struct ScaledEdge {
    int mu = 0;
    int p90 = 0;
    std::vector<int> step_minutes;
};

struct ScaledGraph {
    const Graph* g = nullptr;
    std::vector<ScaledEdge> edges;
};

int scale_minutes(double base, double factor) {
    if (base <= 0.0) return 0;
    const int r = int_half_up(base * factor);
    return r < 1 ? 1 : r;
}

ScaledGraph build_scaled_graph(const Graph& g, double factor) {
    ScaledGraph sg;
    sg.g = &g;
    sg.edges.reserve(g.walk_edges.size());
    for (const auto& e : g.walk_edges) {
        ScaledEdge se;
        int mu = 0;
        if (!e.steps.empty()) {
            se.step_minutes.reserve(e.steps.size());
            for (const auto& st : e.steps) {
                const int m = scale_minutes(st.minutes, factor);
                se.step_minutes.push_back(m);
                mu += m;
            }
        } else {
            mu = scale_minutes(e.minutes, factor);
        }
        se.mu = mu;
        int p90 = static_cast<int>(std::ceil(e.p90_minutes * factor));
        if (p90 < mu) p90 = mu;
        se.p90 = p90;
        sg.edges.push_back(std::move(se));
    }
    return sg;
}

// ---------- 步行最短路（从单一源点，Dijkstra；与 Python 参考实现同序同 tie-break） ----------

struct WalkPath {
    bool reachable = false;
    int mu = 0;
    int p90 = 0;
    double meters = 0.0;
    std::vector<std::size_t> edges;
};

struct WalkTree {
    std::unordered_map<std::string, int> dist;
    std::unordered_map<std::string, std::size_t> prev;
};

WalkTree compute_tree(const ScaledGraph& sg, const std::string& start) {
    WalkTree t;
    using Item = std::pair<int, std::string>;
    std::priority_queue<Item, std::vector<Item>, std::greater<Item>> pq;
    t.dist[start] = 0;
    pq.push(Item{0, start});
    while (!pq.empty()) {
        const Item cur = pq.top();
        pq.pop();
        const int d = cur.first;
        const std::string& u = cur.second;
        const auto dit = t.dist.find(u);
        if (dit == t.dist.end() || d > dit->second) continue;
        const auto oit = sg.g->out_edges.find(u);
        if (oit == sg.g->out_edges.end()) continue;
        for (const std::size_t ei : oit->second) {
            const WalkEdge& e = sg.g->walk_edges[ei];
            const int nd = d + sg.edges[ei].mu;
            const auto it = t.dist.find(e.to);
            if (it == t.dist.end() || nd < it->second) {
                t.dist[e.to] = nd;
                t.prev[e.to] = ei;
                pq.push(Item{nd, e.to});
            }
        }
    }
    return t;
}

WalkPath make_path(const ScaledGraph& sg, const WalkTree& t, const std::string& start,
                   const std::string& target) {
    WalkPath p;
    const auto it = t.dist.find(target);
    if (it == t.dist.end()) return p;
    p.reachable = true;
    p.mu = it->second;
    std::vector<std::size_t> rev;
    std::string cur = target;
    while (cur != start) {
        const auto pit = t.prev.find(cur);
        if (pit == t.prev.end()) {
            p.reachable = false;
            p.mu = 0;
            return p;
        }
        rev.push_back(pit->second);
        cur = sg.g->walk_edges[pit->second].from;
    }
    p.edges.assign(rev.rbegin(), rev.rend());
    for (const std::size_t ei : p.edges) {
        p.p90 += sg.edges[ei].p90;
        p.meters += sg.g->walk_edges[ei].distance_m;
    }
    return p;
}

// ---------- 候选 ----------

struct Candidate {
    bool is_walk = false;
    int construction_index = 0;
    WalkPath walk;
    std::size_t ride_index = 0;
    WalkPath w1;
    WalkPath w2;
    int ride_adj = 0;
    int board = 0;
    std::vector<Minutes> deps;  // 服务日当天的绝对分钟（升序）
    bool has_latest = false;
    Minutes latest = 0;
};

bool walk_latest(const Candidate& c, Minutes deadline, Minutes& out) {
    out = deadline - c.walk.p90 - kSafetyBuffer;
    return true;
}

bool bus_latest(const Candidate& c, Minutes deadline, Minutes& out) {
    bool any = false;
    Minutes best = 0;
    for (const Minutes d : c.deps) {
        if (d + c.ride_adj + c.w2.p90 <= deadline) {
            const Minutes v = d - c.board - c.w1.p90 - kSafetyBuffer;
            if (!any || v > best) {
                best = v;
                any = true;
            }
        }
    }
    if (any) out = best;
    return any;
}

double walk_prob(const Candidate& c, Minutes depart, Minutes deadline) {
    const double mu = static_cast<double>(c.walk.mu);
    const double p90 = static_cast<double>(c.walk.p90);
    const double sigma = std::max((p90 - mu) / kSigmaDivisor, 0.0);
    if (sigma <= 0.0) return (depart + c.walk.mu <= deadline) ? 1.0 : 0.0;
    return normal_cdf(static_cast<double>(deadline - depart - c.walk.mu) / sigma);
}

double bus_prob(const Candidate& c, Minutes depart, Minutes deadline, double reliability) {
    const double mu1 = static_cast<double>(c.w1.mu);
    const double p90_1 = static_cast<double>(c.w1.p90);
    const double p90_2 = static_cast<double>(c.w2.p90);
    bool feasible = false;
    for (const Minutes d : c.deps) {
        if (d + c.ride_adj + c.w2.p90 <= deadline) {
            feasible = true;
            break;
        }
    }
    if (!feasible) return 0.0;  // 无可行班次 → latest=null，概率 0（late）
    const double sigma1 = std::max((p90_1 - mu1) / kSigmaDivisor, 0.5);
    const double sigma2 = std::max((p90_2 - static_cast<double>(c.w2.mu)) / kSigmaDivisor, 0.0);
    double prob = 0.0;
    bool first = true;
    double prev = 0.0;
    for (const Minutes d : c.deps) {
        if (d - c.board < depart + c.w1.mu) continue;
        if (d + c.ride_adj + c.w2.mu > deadline) continue;
        const double cur = normal_cdf(
            static_cast<double>(d - c.board - depart - c.w1.mu) / sigma1);
        double catchp;
        if (first) {
            catchp = cur;
        } else {
            catchp = cur - normal_cdf(
                static_cast<double>(static_cast<std::int64_t>(prev) - c.board - depart - c.w1.mu) / sigma1);
        }
        double walk2_ok;
        if (sigma2 <= 0.0) {
            walk2_ok = (d + c.ride_adj + c.w2.mu <= deadline) ? 1.0 : 0.0;
        } else {
            walk2_ok = normal_cdf(
                static_cast<double>(deadline - d - c.ride_adj - c.w2.mu) / sigma2);
        }
        if (catchp > 0.0) prob += catchp * walk2_ok;
        prev = static_cast<double>(d);
        first = false;
    }
    return std::min(prob * reliability, 1.0);
}

// ---------- 响应组装 ----------

struct Weights {
    double time;
    double walk;
    double wait;
    double boarding;
    double weather;
};

Weights weights_for(const std::string& pref) {
    if (pref == "fastest") return Weights{1.0, 0.15, 0.15, 1.0, 0.6};
    if (pref == "least_walk") return Weights{0.8, 2.0, 0.2, 1.5, 1.2};
    if (pref == "least_transfer") return Weights{1.0, 0.4, 0.2, 8.0, 0.8};
    return Weights{1.0, 0.6, 0.4, 2.0, 1.2};
}

std::string pref_zh(const std::string& pref) {
    if (pref == "least_walk") return "少走路";
    if (pref == "least_transfer") return "少换乘";
    if (pref == "fastest") return "最快";
    return "";
}

Json place_ref(const Graph& g, const std::string& id) {
    Json p;
    p["node_id"] = id;
    p["name"] = g.display(id);
    if (g.has(id)) {
        const Node& n = g.node(id);
        if (n.has_lonlat) {
            p["lon"] = n.lon;
            p["lat"] = n.lat;
        }
    }
    return p;
}

Json source_json(const std::string& type, const std::string& updated_at) {
    Json s;
    s["type"] = type.empty() ? "unknown" : type;
    s["updated_at"] = updated_at;
    return s;
}

struct WalkLegsOut {
    Json legs = Json::array();
    Minutes cursor = 0;
    std::vector<std::string> confs;
    std::vector<std::string> road_seq;  // 路径上全部 step 的 road_name（按 steps 顺序，含通用名）
};

WalkLegsOut build_walk_legs(const ScaledGraph& sg, const WalkPath& wp, Minutes cursor) {
    WalkLegsOut out;
    out.cursor = cursor;
    const Graph& g = *sg.g;
    for (const std::size_t ei : wp.edges) {
        const WalkEdge& e = g.walk_edges[ei];
        const ScaledEdge& se = sg.edges[ei];
        Json leg;
        leg["mode"] = "walk";
        leg["from"] = place_ref(g, e.from);
        leg["to"] = place_ref(g, e.to);
        leg["start_at"] = format_iso(cursor);
        cursor += se.mu;
        leg["end_at"] = format_iso(cursor);
        leg["minutes"] = se.mu;
        leg["distance_m"] = int_half_up(e.distance_m);

        Json steps = Json::array();
        std::vector<std::string> leg_road_names;
        for (std::size_t k = 0; k < e.steps.size(); ++k) {
            const Step& st = e.steps[k];
            const int sm = k < se.step_minutes.size() ? se.step_minutes[k] : 0;
            Json js;
            js["index"] = st.index;
            js["turn"] = st.turn;
            js["direction"] = st.direction;
            js["road_name"] = st.road_name;
            js["distance_m"] = int_half_up(st.distance_m);
            js["minutes"] = sm;
            js["instruction"] = st.instruction;
            steps.push_back(js);
            if (!st.road_name.empty()) {
                out.road_seq.push_back(st.road_name);
                push_distinct(leg_road_names, st.road_name);
            }
        }
        leg["steps"] = steps;
        leg["road_names"] = leg_road_names;

        Json geom = Json::array();
        for (const auto& pt : e.geometry) geom.push_back(Json::array({pt[0], pt[1]}));
        leg["geometry"] = geom;
        leg["confidence"] = e.confidence;
        leg["source"] = source_json(e.source_type, e.source_updated_at);
        leg["notes"] = e.note;

        out.legs.push_back(leg);
        out.confs.push_back(e.confidence);
    }
    out.cursor = cursor;
    return out;
}

struct Built {
    Json journey;
    double score_raw = 0.0;
    double prob_raw = 0.0;
    std::string level;
    int boardings = 0;
    int walk_minutes = 0;
    int wait_minutes = 0;
    int total_minutes = 0;
    int arrive = 0;
    int construction_index = 0;
};

struct BuildInput {
    const ScaledGraph* sg = nullptr;
    const WeatherDerived* wd = nullptr;
    const Candidate* cand = nullptr;
    const std::string* origin_id = nullptr;
    const std::string* target_id = nullptr;
    Minutes depart = 0;
    bool has_deadline = false;
    Minutes deadline = 0;
    bool has_prob = false;
    double prob_raw = 0.0;
    std::string level;
    std::string label;
    bool is_best = false;
    std::string journey_id;
    const Weights* weights = nullptr;
    std::string pref;
};

Built build_journey(const BuildInput& in) {
    const ScaledGraph& sg = *in.sg;
    const Graph& g = *sg.g;
    const WeatherDerived& wd = *in.wd;
    const Candidate& c = *in.cand;
    const std::string& origin_id = *in.origin_id;
    const std::string& target_id = *in.target_id;
    const Weights& w = *in.weights;

    Json legs = Json::array();
    std::vector<std::string> confs;
    std::vector<std::string> road_seq;
    double walk_m = 0.0;
    int walk_minutes_sum = 0;
    int wait_minutes = 0;
    int ride_minutes = 0;
    int boardings = 0;
    bool has_walk_leg = false;
    bool has_bus_leg = false;
    Minutes cursor = in.depart;

    std::string title;
    std::vector<std::string> path_nodes;
    std::vector<std::string> waypoints;

    if (c.is_walk) {
        WalkLegsOut lo = build_walk_legs(sg, c.walk, cursor);
        for (const auto& l : lo.legs) legs.push_back(l);
        cursor = lo.cursor;
        confs.insert(confs.end(), lo.confs.begin(), lo.confs.end());
        road_seq = lo.road_seq;
        walk_m = c.walk.meters;
        walk_minutes_sum = c.walk.mu;
        has_walk_leg = !c.walk.edges.empty();

        // path.nodes / waypoints / road_names / title（§3.2）
        path_nodes.push_back(origin_id);
        push_dedupe_adjacent(path_nodes, target_id);
        std::vector<std::string> named;
        for (const auto& r : road_seq) {
            if (!is_generic_road(r)) push_distinct(named, r);
        }
        waypoints.push_back(g.display(origin_id));
        if (!named.empty()) {
            for (const auto& r : named) push_dedupe_adjacent(waypoints, r);
        } else {
            for (const auto& r : road_seq) push_dedupe_adjacent(waypoints, r);
        }
        push_dedupe_adjacent(waypoints, g.display(target_id));

        std::vector<std::string> road_names;
        for (const auto& r : road_seq) {
            push_distinct(road_names, r);
            if (road_names.size() >= 8) break;
        }
        std::string first_named;
        for (const auto& r : road_seq) {
            if (!is_generic_road(r)) {
                first_named = r;
                break;
            }
        }
        title = first_named.empty() ? "步行" : ("步行 · 经" + first_named);
    } else {
        const BusRide& r = g.bus_rides[c.ride_index];

        WalkLegsOut lo1 = build_walk_legs(sg, c.w1, cursor);
        for (const auto& l : lo1.legs) legs.push_back(l);
        cursor = lo1.cursor;
        confs.insert(confs.end(), lo1.confs.begin(), lo1.confs.end());
        has_walk_leg = !c.w1.edges.empty();
        walk_minutes_sum += c.w1.mu;
        walk_m += c.w1.meters;

        // 选一班：最早"赶得上且（有 deadline 时）能到"的；否则最早赶得上的；再否则末班（正常不会走到）。
        const Minutes ready = in.depart + c.w1.mu;
        bool found = false;
        Minutes chosen = 0;
        for (const Minutes d : c.deps) {
            if (d - c.board < ready) continue;
            if (in.has_deadline && d + c.ride_adj + c.w2.mu > in.deadline) continue;
            chosen = d;
            found = true;
            break;
        }
        if (!found) {
            for (const Minutes d : c.deps) {
                if (d - c.board >= ready) {
                    chosen = d;
                    found = true;
                    break;
                }
            }
        }
        if (!found) chosen = c.deps.back();  // 候选生成阶段已保证有赶得上的班次；保底不崩
        int wait = static_cast<int>(chosen - ready);
        if (wait < 0) wait = 0;

        Json wait_leg;
        wait_leg["mode"] = "wait";
        wait_leg["from"] = place_ref(g, r.from);
        wait_leg["to"] = place_ref(g, r.from);
        wait_leg["start_at"] = format_iso(cursor);
        cursor += wait;
        wait_leg["end_at"] = format_iso(cursor);
        wait_leg["minutes"] = wait;
        wait_leg["distance_m"] = 0;
        wait_leg["notes"] = "在" + g.display(r.from) + "等 " + std::to_string(wait) + " 分钟，乘 "
                          + format_hhmm(chosen) + " " + r.line_name + "（" + r.direction + "）";
        wait_leg["confidence"] = r.confidence;
        wait_leg["source"] = source_json(r.source_type, r.source_updated_at);
        legs.push_back(wait_leg);
        confs.push_back(r.confidence);
        wait_minutes = wait;

        Json bus_leg;
        bus_leg["mode"] = "campus_bus";
        bus_leg["line_id"] = r.line_id;
        bus_leg["line_name"] = r.line_name;
        bus_leg["vehicle"] = r.vehicle;
        bus_leg["direction"] = r.direction;
        bus_leg["from"] = place_ref(g, r.from);
        bus_leg["to"] = place_ref(g, r.to);
        bus_leg["start_at"] = format_iso(cursor);
        cursor += c.ride_adj;
        bus_leg["end_at"] = format_iso(cursor);
        bus_leg["minutes"] = c.ride_adj;
        bus_leg["distance_m"] = nullptr;
        bus_leg["stops"] = r.stops;
        std::string bus_note = r.note.empty()
                                   ? (r.line_name + r.direction + "；乘车时长为估算")
                                   : r.note;
        if (wd.delay > 0) {
            bus_note += "（含" + wd.label + " +" + std::to_string(wd.delay) + " 分钟）";
        }
        bus_leg["notes"] = bus_note;
        bus_leg["confidence"] = r.confidence;
        bus_leg["source"] = source_json(r.source_type, r.source_updated_at);
        legs.push_back(bus_leg);
        confs.push_back(r.confidence);
        has_bus_leg = true;
        boardings = 1;
        ride_minutes = c.ride_adj;

        WalkLegsOut lo2 = build_walk_legs(sg, c.w2, cursor);
        for (const auto& l : lo2.legs) legs.push_back(l);
        cursor = lo2.cursor;
        confs.insert(confs.end(), lo2.confs.begin(), lo2.confs.end());
        has_walk_leg = has_walk_leg || !c.w2.edges.empty();
        walk_minutes_sum += c.w2.mu;
        walk_m += c.w2.meters;

        // path.nodes / waypoints / road_names / title
        path_nodes.push_back(origin_id);
        push_dedupe_adjacent(path_nodes, r.from);
        push_dedupe_adjacent(path_nodes, r.to);
        push_dedupe_adjacent(path_nodes, target_id);
        waypoints.push_back(g.display(origin_id));
        push_dedupe_adjacent(waypoints, g.display(r.from));
        push_dedupe_adjacent(waypoints, g.display(r.to));
        push_dedupe_adjacent(waypoints, g.display(target_id));
        if (r.vehicle == r.line_name) {
            title = r.vehicle + "（" + r.direction + "）";
        } else {
            title = r.vehicle + " · " + r.line_name + "（" + r.direction + "）";
        }
    }

    const int arrive = static_cast<int>(cursor);
    const int total = arrive - static_cast<int>(in.depart);
    const int walk_meters = int_half_up(walk_m);
    const bool weather_effective = wd.provided && wd.effective;

    // ---- summary ----
    Json summary;
    summary["depart_at"] = format_iso(in.depart);
    summary["arrive_at"] = format_iso(cursor);
    summary["total_minutes"] = total;
    summary["walk_minutes"] = walk_minutes_sum;
    summary["wait_minutes"] = wait_minutes;
    summary["ride_minutes"] = ride_minutes;
    summary["walk_meters"] = walk_meters;
    summary["boardings"] = boardings;
    summary["transfers"] = std::max(0, boardings - 1);
    summary["cost_cny"] = nullptr;

    // ---- on_time ----
    Json on_time;
    on_time["probability"] = in.has_prob ? Json(round_to(in.prob_raw, 1000.0)) : Json(nullptr);
    on_time["level"] = in.has_prob ? in.level : std::string("unknown");
    on_time["deadline"] = in.has_deadline ? Json(format_iso(in.deadline)) : Json(nullptr);
    on_time["latest_depart_at"] =
        (in.has_deadline && c.has_latest) ? Json(format_iso(c.latest)) : Json(nullptr);
    on_time["assumptions"] = Json::array({
        "步行耗时按 p50 估算，σ 由 p90 反推",
        "叮叮车/校园巴士按表列班次与准点率假设估算，未含实时到站",
        "未计入排队、找车等额外耗时",
    });

    // ---- score ----
    const double b_time = static_cast<double>(total) * w.time;
    const double b_walk = static_cast<double>(walk_minutes_sum) * w.walk;
    const double b_wait = static_cast<double>(wait_minutes) * w.wait;
    const double b_boarding = static_cast<double>(boardings) * w.boarding;
    const double b_weather =
        (static_cast<double>(walk_minutes_sum) * wd.ww + static_cast<double>(wait_minutes) * wd.ww_wait)
        * w.weather;
    const double score_raw = b_time + b_walk + b_wait + b_boarding + b_weather;

    Json breakdown;
    breakdown["time"] = round_to(b_time, 100.0);
    breakdown["walk"] = round_to(b_walk, 100.0);
    breakdown["wait"] = round_to(b_wait, 100.0);
    breakdown["boarding"] = round_to(b_boarding, 100.0);
    breakdown["weather"] = round_to(b_weather, 100.0);

    Json reasons = Json::array();
    if (c.is_walk) {
        reasons.push_back("全程步行约 " + std::to_string(total) + " 分钟，步行约 "
                          + std::to_string(walk_meters) + " 米");
    } else {
        const BusRide& r = g.bus_rides[c.ride_index];
        reasons.push_back("乘 " + r.line_name + "（" + r.direction + "）约 "
                          + std::to_string(ride_minutes) + " 分钟；全程约 " + std::to_string(total)
                          + " 分钟，其中步行 " + std::to_string(walk_minutes_sum) + " 分钟、候车 "
                          + std::to_string(wait_minutes) + " 分钟");
    }
    if (weather_effective) {
        reasons.push_back("已按" + wd.label + "折算：步行速度 ×" + fmt_factor(wd.walk_factor)
                          + "，并计入步行/候车舒适度");
    }
    if (!in.pref.empty() && in.pref != "balanced") {
        reasons.push_back("按“" + pref_zh(in.pref) + "”偏好排序");
    }

    Json score;
    score["total"] = round_to(score_raw, 100.0);
    score["breakdown"] = breakdown;
    score["reasons"] = reasons;

    // ---- path ----
    Json path;
    path["nodes"] = path_nodes;
    path["waypoints"] = waypoints;
    if (c.is_walk) {
        std::vector<std::string> road_names;
        for (const auto& r : road_seq) {
            push_distinct(road_names, r);
            if (road_names.size() >= 8) break;
        }
        path["road_names"] = road_names;
    } else {
        path["road_names"] = Json::array();
    }

    // ---- weather_adjustment ----
    Json wa;
    wa["applied"] = weather_effective;
    wa["walk_speed_factor"] = wd.walk_factor;
    wa["bus_ride_delay_minutes"] = wd.delay;
    wa["notes"] = weather_effective ? Json(wd.impacts) : Json::array();

    // ---- confidence / unverified ----
    std::string confidence = c.is_walk ? "L1" : "L0";
    if (!confs.empty()) {
        confidence = confs[0];
        for (const auto& cf : confs) {
            if (conf_rank(cf) < conf_rank(confidence)) confidence = cf;
        }
    }
    // 人工估算步道（博学楼群步道 / 站前步道；walk leg L0 或 source.type=manual-estimate）需要额外声明。
    bool has_manual_walk = false;
    for (const auto& l : legs) {
        if (l.value("mode", std::string()) != "walk") continue;
        if (l.value("confidence", std::string()) == "L0") has_manual_walk = true;
        if (l.contains("source") && l.at("source").is_object()
            && l.at("source").value("type", std::string()) == "manual-estimate") {
            has_manual_walk = true;
        }
        if (l.contains("steps") && l.at("steps").is_array()) {
            for (const auto& st : l.at("steps")) {
                const std::string rn = st.value("road_name", std::string());
                if (rn == "博学楼群步道" || rn == "站前步道") has_manual_walk = true;
            }
        }
    }
    Json unverified = Json::array();
    unverified.push_back("步行耗时按 OSM 距离与 1.2 m/s 估算，未经实地实测");
    if (has_manual_walk) {
        unverified.push_back("含校内人工估算步道（博学楼群步道/站前步道，OSM 未画连廊/入口）");
    }
    if (has_bus_leg) {
        unverified.push_back("叮叮车/校园巴士乘车时长与发班间隔含估算假设，未含满载拒载");
    }

    // ---- journey ----
    Json journey;
    journey["journey_id"] = in.journey_id;
    journey["label"] = in.label;
    journey["title"] = title;
    journey["is_best"] = in.is_best;
    Json modes = Json::array();
    if (has_walk_leg) modes.push_back("walk");
    if (has_bus_leg) modes.push_back("campus_bus");
    journey["modes"] = modes;
    journey["summary"] = summary;
    journey["on_time"] = on_time;
    journey["score"] = score;
    journey["legs"] = legs;
    journey["path"] = path;
    journey["weather_adjustment"] = wa;
    journey["confidence"] = confidence;
    journey["unverified_conditions"] = unverified;

    Built out;
    out.journey = std::move(journey);
    out.score_raw = score_raw;
    out.prob_raw = in.prob_raw;
    out.level = in.level;
    out.boardings = boardings;
    out.walk_minutes = walk_minutes_sum;
    out.wait_minutes = wait_minutes;
    out.total_minutes = total;
    out.arrive = arrive;
    out.construction_index = c.construction_index;
    return out;
}

bool score_key_less(const Built& a, const Built& b) {
    if (a.score_raw != b.score_raw) return a.score_raw < b.score_raw;
    if (a.boardings != b.boardings) return a.boardings < b.boardings;
    if (a.walk_minutes != b.walk_minutes) return a.walk_minutes < b.walk_minutes;
    if (a.arrive != b.arrive) return a.arrive < b.arrive;
    return a.construction_index < b.construction_index;
}

// 支配（§4.3）：Y 在 total/walk_minutes/wait_minutes/boardings 四项上均不差于 X，且
// (至少一项严格) 或 (四项全等且 Y.score 更低 / 同分构造在前) ⇒ 剔除 X。
bool dominates(const Built& y, const Built& x) {
    if (y.total_minutes > x.total_minutes) return false;
    if (y.walk_minutes > x.walk_minutes) return false;
    if (y.wait_minutes > x.wait_minutes) return false;
    if (y.boardings > x.boardings) return false;
    if (y.total_minutes < x.total_minutes || y.walk_minutes < x.walk_minutes
        || y.wait_minutes < x.wait_minutes || y.boardings < x.boardings) {
        return true;
    }
    if (y.score_raw < x.score_raw) return true;
    if (y.score_raw == x.score_raw && y.construction_index < x.construction_index) return true;
    return false;
}

template <typename T, typename GetBuilt>
std::vector<T> prune_dominated(const std::vector<T>& items, GetBuilt get) {
    std::vector<T> out;
    out.reserve(items.size());
    for (std::size_t i = 0; i < items.size(); ++i) {
        bool dominated = false;
        for (std::size_t j = 0; j < items.size(); ++j) {
            if (i == j) continue;
            if (dominates(get(items[j]), get(items[i]))) {
                dominated = true;
                break;
            }
        }
        if (!dominated) out.push_back(items[i]);
    }
    return out;
}

struct ParsedRequest {
    Json origin;
    Json destination;
    std::string origin_id;
    std::string target_id;
    std::string mode;
    Minutes now = 0;
    Minutes start = 0;
    Minutes deadline = 0;
    bool has_deadline = false;
    std::string pref = "balanced";
    int max_candidates = 5;
    bool include_walk = true;
    bool include_bus = true;
    WeatherDerived wd;
};

bool parse_request(const Json& req, ParsedRequest& p, Json& err) {
    if (!req.is_object()) {
        err = make_error("INVALID_REQUEST", "BAD_REQUEST", "请求必须是 JSON 对象", "");
        return false;
    }
    for (const char* key : {"origin", "destination", "time"}) {
        if (!req.contains(key) || !req.at(key).is_object()) {
            err = make_error("INVALID_REQUEST", "BAD_REQUEST",
                             std::string("缺少必填字段或类型错误: ") + key, "");
            return false;
        }
    }
    p.origin = req.at("origin");
    p.destination = req.at("destination");
    const Json& t = req.at("time");

    if (!detail::json_str(p.origin, "node_id", p.origin_id) || p.origin_id.empty()) {
        err = make_error("INVALID_REQUEST", "BAD_REQUEST", "origin.node_id 缺失或类型错误", "");
        return false;
    }
    if (!detail::json_str(p.destination, "node_id", p.target_id) || p.target_id.empty()) {
        err = make_error("INVALID_REQUEST", "BAD_REQUEST", "destination.node_id 缺失或类型错误", "");
        return false;
    }
    if (p.origin_id == p.target_id) {
        err = make_error("INVALID_REQUEST", "BAD_REQUEST", "起点与终点相同", "");
        return false;
    }

    if (!detail::json_str(t, "mode", p.mode)
        || (p.mode != "depart_now" && p.mode != "depart_at" && p.mode != "arrive_by")) {
        err = make_error("INVALID_REQUEST", "BAD_REQUEST",
                         "time.mode 必须是 depart_now / depart_at / arrive_by", "");
        return false;
    }

    p.now = now_minutes();
    p.start = p.now;
    p.deadline = 0;
    p.has_deadline = false;

    const bool has_value = t.contains("value") && !t.at("value").is_null();
    if (p.mode == "depart_now") {
        if (has_value) {
            err = make_error("INVALID_REQUEST", "BAD_REQUEST",
                             "depart_now 时 time.value 必须为 null", "");
            return false;
        }
    } else {
        if (!has_value || !t.at("value").is_string()) {
            err = make_error("INVALID_REQUEST", "BAD_REQUEST",
                             "depart_at / arrive_by 必须提供 time.value", "");
            return false;
        }
        const auto parsed = parse_iso(t.at("value").get<std::string>());
        if (!parsed.has_value()) {
            err = make_error("INVALID_REQUEST", "BAD_REQUEST",
                             "time.value 不是合法的 ISO 8601 时间", "");
            return false;
        }
        if (p.mode == "depart_at") {
            p.start = *parsed;
            if (p.start > p.now + kMaxWindowMinutes) {
                err = make_error("INVALID_REQUEST", "BAD_REQUEST",
                                 "仅支持 72 小时内的出发时刻", "");
                return false;
            }
        } else {
            p.deadline = *parsed;
            p.has_deadline = true;
            if (p.deadline < p.now) {
                err = make_error("INVALID_REQUEST", "BAD_REQUEST",
                                 "最晚到达时间已过去", "是否指明天？");
                return false;
            }
            if (p.deadline > p.now + kMaxWindowMinutes) {
                err = make_error("INVALID_REQUEST", "BAD_REQUEST",
                                 "仅支持 72 小时内的到达时刻", "");
                return false;
            }
        }
    }

    // ---- preferences ----
    if (req.contains("preferences") && !req.at("preferences").is_null()) {
        const Json& prefs = req.at("preferences");
        if (!prefs.is_array()) {
            err = make_error("INVALID_REQUEST", "BAD_REQUEST", "preferences 必须是数组", "");
            return false;
        }
        if (prefs.size() > 1) {
            err = make_error("INVALID_REQUEST", "BAD_REQUEST", "preferences 最多 1 项", "");
            return false;
        }
        if (prefs.size() == 1) {
            const bool ok = prefs[0].is_string();
            if (ok) p.pref = prefs[0].get<std::string>();
            if (!ok || (p.pref != "balanced" && p.pref != "fastest" && p.pref != "least_walk"
                        && p.pref != "least_transfer")) {
                err = make_error("INVALID_REQUEST", "BAD_REQUEST",
                                 "preferences[0] 必须是 balanced / fastest / least_walk / least_transfer",
                                 "");
                return false;
            }
        }
    }

    // ---- options ----
    if (req.contains("options") && !req.at("options").is_null()) {
        const Json& opt = req.at("options");
        if (!opt.is_object()) {
            err = make_error("INVALID_REQUEST", "BAD_REQUEST", "options 必须是对象", "");
            return false;
        }
        if (opt.contains("max_candidates") && !opt.at("max_candidates").is_null()) {
            const Json& mc = opt.at("max_candidates");
            if (!mc.is_number_integer()) {
                err = make_error("INVALID_REQUEST", "BAD_REQUEST",
                                 "options.max_candidates 必须是 1–8 的整数", "");
                return false;
            }
            const long long v = mc.get<long long>();
            if (v < 1 || v > 8) {
                err = make_error("INVALID_REQUEST", "BAD_REQUEST",
                                 "options.max_candidates 必须是 1–8 的整数", "");
                return false;
            }
            p.max_candidates = static_cast<int>(v);
        }
        if (opt.contains("include_modes") && !opt.at("include_modes").is_null()) {
            const Json& im = opt.at("include_modes");
            bool w = false, b = false, bad = false;
            if (!im.is_array() || im.empty()) {
                bad = true;
            } else {
                for (const auto& x : im) {
                    if (!x.is_string()) { bad = true; break; }
                    const std::string s = x.get<std::string>();
                    if (s == "walk") {
                        if (w) { bad = true; break; }
                        w = true;
                    } else if (s == "campus_bus") {
                        if (b) { bad = true; break; }
                        b = true;
                    } else {
                        bad = true;
                        break;
                    }
                }
            }
            if (bad) {
                err = make_error("INVALID_REQUEST", "BAD_REQUEST",
                                 "options.include_modes 必须是 walk / campus_bus 的非空子集", "");
                return false;
            }
            p.include_walk = w;
            p.include_bus = b;
        }
    }

    p.wd = derive_weather(req);
    return true;
}

Json plan_on_graph(const ParsedRequest& p, const Graph& g) {
    const std::string& origin_id = p.origin_id;
    const std::string& target_id = p.target_id;
    const std::string& mode = p.mode;
    const Minutes now = p.now;
    const Minutes start = p.start;
    const Minutes deadline = p.deadline;
    const bool has_deadline = p.has_deadline;
    const std::string& pref = p.pref;
    const int max_candidates = p.max_candidates;
    const bool include_walk = p.include_walk;
    const bool include_bus = p.include_bus;
    const WeatherDerived& wd = p.wd;
    const Json& o = p.origin;
    const Json& d = p.destination;

    if (!g.has(origin_id) || !g.has(target_id)) {
        return make_error("NO_ROUTE", "NO_EDGE", "起点或终点不在节点表中",
                          "请核对 node_id（三校区地点表见 data/graph.campus-mm.json）");
    }

    // ---- 步行图/候选生成（§4.1） ----
    const ScaledGraph sg = build_scaled_graph(g, wd.walk_factor);

    std::map<std::string, WalkTree> trees;
    auto tree_for = [&trees, &sg](const std::string& src) -> const WalkTree& {
        auto it = trees.find(src);
        if (it == trees.end()) it = trees.emplace(src, compute_tree(sg, src)).first;
        return it->second;
    };

    // 给定服务日（本地日序号）与“出发锚点”生成候选：
    //   纯步行（若 include_walk）+ 每条 bus_ride 一段（若 include_bus、服务日匹配、接驳可达、
    //   且至少有一班从锚点还赶得上）。候选顺序 = 构造顺序：先步行，再按 bus_rides 图序。
    auto build_candidates_for = [&](std::int64_t svc_day, Minutes anchor) -> std::vector<Candidate> {
        std::vector<Candidate> out;
        const int svc_weekday = iso_weekday(svc_day);
        const Minutes svc_day_start = svc_day * 1440 - 8 * 60;

        if (include_walk) {
            const WalkTree& tr = tree_for(origin_id);
            WalkPath wp = make_path(sg, tr, origin_id, target_id);
            if (wp.reachable) {
                Candidate c;
                c.is_walk = true;
                c.walk = wp;
                c.construction_index = static_cast<int>(out.size());
                out.push_back(std::move(c));
            }
        }
        if (include_bus) {
            std::set<std::tuple<std::string, std::string, std::string, std::string>> seen;
            for (std::size_t ri = 0; ri < g.bus_rides.size(); ++ri) {
                const BusRide& r = g.bus_rides[ri];
                if (r.departures.empty()) continue;
                if (!r.service_days.empty()) {
                    if (std::find(r.service_days.begin(), r.service_days.end(), svc_weekday)
                        == r.service_days.end()) {
                        continue;
                    }
                }
                const auto key = std::make_tuple(r.line_id, r.direction, r.from, r.to);
                if (!seen.insert(key).second) continue;

                const WalkTree& tr_origin = tree_for(origin_id);
                WalkPath w1 = make_path(sg, tr_origin, origin_id, r.from);
                if (!w1.reachable) continue;
                const WalkTree& tr_to = tree_for(r.to);
                WalkPath w2 = make_path(sg, tr_to, r.to, target_id);
                if (!w2.reachable) continue;

                Candidate c;
                c.is_walk = false;
                c.ride_index = ri;
                c.w1 = w1;
                c.w2 = w2;
                c.ride_adj = r.ride_minutes + wd.delay;
                c.board = r.board_buffer;
                for (const int dep : r.departures) c.deps.push_back(svc_day_start + dep);
                std::sort(c.deps.begin(), c.deps.end());

                // 至少要有一班"从出发锚点还赶得上"的班次；否则丢弃（不造负等待/过去班次）。
                bool any_catchable = false;
                for (const Minutes dd : c.deps) {
                    if (dd - c.board >= anchor + c.w1.mu) {
                        any_catchable = true;
                        break;
                    }
                }
                if (!any_catchable) continue;

                c.construction_index = static_cast<int>(out.size());
                out.push_back(std::move(c));
            }
        }
        return out;
    };

    // 服务日期：有 deadline 用 deadline 的本地日期，否则用出发的本地日期。
    const Minutes service_anchor = has_deadline ? deadline : start;
    const std::int64_t service_day = local_day_index(service_anchor);
    std::vector<Candidate> candidates =
        build_candidates_for(service_day, has_deadline ? now : start);

    if (candidates.empty()) {
        return make_error("NO_ROUTE", "NO_EDGE", "两点之间没有可行路线", "");
    }

    const Weights weights = weights_for(pref);
    auto build_at = [&](const Candidate& c, Minutes depart, bool has_prob, double prob_raw,
                        const std::string& level, const std::string& label, bool is_best,
                        const std::string& id) -> Built {
        BuildInput bi;
        bi.sg = &sg;
        bi.wd = &wd;
        bi.cand = &c;
        bi.origin_id = &origin_id;
        bi.target_id = &target_id;
        bi.depart = depart;
        bi.has_deadline = has_deadline;
        bi.deadline = deadline;
        bi.has_prob = has_prob;
        bi.prob_raw = prob_raw;
        bi.level = level;
        bi.label = label;
        bi.is_best = is_best;
        bi.journey_id = id;
        bi.weights = &weights;
        bi.pref = pref;
        return build_journey(bi);
    };

    // 纯步行候选的 total（用于裁剪）；built 与 candidates 同序。 -1 表示没有纯步行候选。
    auto find_walk_total = [&](const std::vector<Built>& built) -> int {
        const std::size_t n = std::min(built.size(), candidates.size());
        for (std::size_t k = 0; k < n; ++k) {
            if (candidates[k].is_walk) return built[k].total_minutes;
        }
        return -1;
    };

    Json journeys = Json::array();

    if (has_deadline) {
        // arrive_by：先算 latest；latest=null 的候选直接丢弃（不可行）。
        {
            std::vector<Candidate> feasible;
            feasible.reserve(candidates.size());
            for (auto& c : candidates) {
                Minutes latest = 0;
                const bool ok = c.is_walk ? walk_latest(c, deadline, latest)
                                          : bus_latest(c, deadline, latest);
                if (!ok) continue;
                c.has_latest = true;
                c.latest = latest;
                feasible.push_back(std::move(c));
            }
            candidates = std::move(feasible);
        }

        // NO_ROUTE/DEADLINE_INFEASIBLE 的 fastest_partial：
        // 用 now 出发、服务日期取 now 的本地日期，选“现在出发最快”的候选（arrive 小；并列比 score）。
        auto build_now_fastest = [&](Built& out_built) -> bool {
            const std::int64_t now_day = local_day_index(now);
            std::vector<Candidate> now_cands = build_candidates_for(now_day, now);
            bool have = false;
            for (auto& c : now_cands) {
                Minutes latest = 0;
                const bool ok = c.is_walk ? walk_latest(c, deadline, latest)
                                          : bus_latest(c, deadline, latest);
                c.has_latest = ok;
                if (ok) c.latest = latest;
                const double p = c.is_walk ? walk_prob(c, now, deadline)
                                           : bus_prob(c, now, deadline, wd.reliability);
                const double p_out = round_to(p, 1000.0);
                const std::string lvl = level_of(p_out);
                Built b = build_at(c, now, true, p, lvl, "fastest", false, "j-001");
                if (!have || b.arrive < out_built.arrive
                    || (b.arrive == out_built.arrive && score_key_less(b, out_built))) {
                    out_built = std::move(b);
                    have = true;
                }
            }
            return have;
        };

        auto deadline_infeasible = [&](const Built& fp) -> Json {
            const std::string hint = "可考虑提前出发、改用其他交通方式，或放宽到达时间";
            const double p_out = round_to(fp.prob_raw, 1000.0);
            const std::string msg = "无法在 " + format_iso(deadline) + " 前到达；按当前时间出发最快 "
                                  + format_iso(fp.arrive) + " 到达，准时概率 "
                                  + fmt_num(p_out);
            Json out = make_error("NO_ROUTE", "DEADLINE_INFEASIBLE", msg, hint);
            out["fastest_partial"] = fp.journey;
            out["journeys"] = Json::array();
            out["best_journey_id"] = nullptr;
            return out;
        };

        if (candidates.empty()) {
            Built fp;
            if (!build_now_fastest(fp)) {
                return make_error("NO_ROUTE", "NO_EDGE", "两点之间没有可行路线", "");
            }
            return deadline_infeasible(fp);
        }

        struct Scored {
            int ci = 0;
            Built b;
            double p_raw = 0.0;
            double p_out = 0.0;
            std::string level;
        };
        std::vector<Scored> scored;
        scored.reserve(candidates.size());
        for (std::size_t ci = 0; ci < candidates.size(); ++ci) {
            Candidate& c = candidates[ci];
            // arrive_by 且 latest 非空：depart=max(now, latest)；若 latest 已过则从 now 重算（可能 tight/late）。
            const Minutes dep = std::max(now, c.latest);
            const double p = c.is_walk ? walk_prob(c, dep, deadline)
                                       : bus_prob(c, dep, deadline, wd.reliability);
            const double p_out = round_to(p, 1000.0);
            const std::string lvl = level_of(p_out);
            Built b = build_at(c, dep, true, p, lvl, "", false, "");
            Scored s;
            s.ci = static_cast<int>(ci);
            s.b = std::move(b);
            s.p_raw = p;
            s.p_out = p_out;
            s.level = lvl;
            scored.push_back(std::move(s));
        }

        // 裁剪①：纯步行 total ≤ 15 时，丢弃 total > walk_total + 15 的公交候选。
        std::vector<Built> probe;
        probe.reserve(scored.size());
        for (const auto& s : scored) probe.push_back(s.b);
        const int walk_total = find_walk_total(probe);
        std::vector<Scored> kept;
        kept.reserve(scored.size());
        for (auto& s : scored) {
            const bool is_walk = candidates[s.ci].is_walk;
            if (!is_walk && walk_total >= 0 && walk_total <= 15
                && s.b.total_minutes > walk_total + 15) {
                continue;
            }
            kept.push_back(std::move(s));
        }

        // 裁剪②：支配剔除（§4.3）——排序/取前 max_candidates/选 best 之前。
        kept = prune_dominated(kept, [](const Scored& s) -> const Built& { return s.b; });
        if (kept.empty()) {
            return make_error("NO_ROUTE", "NO_EDGE", "两点之间没有可行路线", "");
        }

        auto less_score = [](const Scored& a, const Scored& b) {
            if (a.b.score_raw != b.b.score_raw) return a.b.score_raw < b.b.score_raw;
            if (a.b.boardings != b.b.boardings) return a.b.boardings < b.b.boardings;
            if (a.b.walk_minutes != b.b.walk_minutes) return a.b.walk_minutes < b.b.walk_minutes;
            if (a.b.arrive != b.b.arrive) return a.b.arrive < b.b.arrive;
            return a.b.construction_index < b.b.construction_index;
        };

        const Scored* best = nullptr;
        {
            std::vector<const Scored*> safe, tight;
            for (const auto& s : kept) {
                if (s.level == "safe") safe.push_back(&s);
                else if (s.level == "tight") tight.push_back(&s);
            }
            const std::vector<const Scored*>* pool = nullptr;
            if (!safe.empty()) pool = &safe;
            else if (!tight.empty()) pool = &tight;
            if (pool != nullptr) {
                for (const Scored* s : *pool) {
                    if (best == nullptr || less_score(*s, *best)) best = s;
                }
            } else {
                // 全部 late：概率最高（p_out 已保留 3 位），并列取分数低。
                for (const auto& s : kept) {
                    if (best == nullptr) {
                        best = &s;
                    } else if (s.p_out > best->p_out) {
                        best = &s;
                    } else if (s.p_out == best->p_out && less_score(s, *best)) {
                        best = &s;
                    }
                }
            }
        }

        if (best->level == "late") {
            Built fp;
            if (!build_now_fastest(fp)) {
                return make_error("NO_ROUTE", "NO_EDGE", "两点之间没有可行路线", "");
            }
            return deadline_infeasible(fp);
        }

        // best 非 late：按最终 journey 排序其余候选（best 固定第一条）。
        Built best_b = best->b;
        std::vector<Built> rest;
        rest.reserve(kept.size());
        for (const auto& s : kept) {
            if (s.ci == best->ci) continue;
            rest.push_back(s.b);
        }
        std::sort(rest.begin(), rest.end(), score_key_less);

        std::vector<Built> final_list;
        final_list.push_back(std::move(best_b));
        for (auto& r : rest) final_list.push_back(std::move(r));
        const int emit_n = std::min<int>(max_candidates, static_cast<int>(final_list.size()));
        for (int i = 0; i < emit_n; ++i) {
            final_list[i].journey["journey_id"] = zero3(i + 1);
            if (i == 0) {
                final_list[i].journey["label"] = "recommended";
                final_list[i].journey["is_best"] = true;
            } else {
                final_list[i].journey["label"] = "alternative";
                final_list[i].journey["is_best"] = false;
            }
            journeys.push_back(final_list[i].journey);
        }
    } else {
        std::vector<Built> built;
        built.reserve(candidates.size());
        for (const auto& c : candidates) {
            built.push_back(build_at(c, start, false, 0.0, "", "", false, ""));
        }
        const int walk_total = find_walk_total(built);
        std::vector<Built> kept;
        kept.reserve(built.size());
        for (std::size_t k = 0; k < built.size(); ++k) {
            const bool is_walk = candidates[k].is_walk;
            if (!is_walk && walk_total >= 0 && walk_total <= 15
                && built[k].total_minutes > walk_total + 15) {
                continue;
            }
            kept.push_back(std::move(built[k]));
        }
        // 支配剔除（§4.3）：排序/截断之前。
        kept = prune_dominated(kept, [](const Built& b) -> const Built& { return b; });
        if (kept.empty()) {
            return make_error("NO_ROUTE", "NO_EDGE", "两点之间没有可行路线", "");
        }
        std::sort(kept.begin(), kept.end(), score_key_less);
        const int emit_n = std::min<int>(max_candidates, static_cast<int>(kept.size()));
        for (int i = 0; i < emit_n; ++i) {
            kept[i].journey["journey_id"] = zero3(i + 1);
            if (i == 0) {
                kept[i].journey["label"] = "recommended";
                kept[i].journey["is_best"] = true;
            } else {
                kept[i].journey["label"] = "alternative";
                kept[i].journey["is_best"] = false;
            }
            journeys.push_back(kept[i].journey);
        }
    }

    // ---- request_echo ----
    auto echo_place = [&](const Json& src, const std::string& id) -> Json {
        Json p;
        p["node_id"] = id;
        std::string nm;
        if (detail::json_str(src, "name", nm) && !nm.empty()) p["name"] = nm;
        else p["name"] = g.display(id);
        return p;
    };
    Json echo;
    echo["origin"] = echo_place(o, origin_id);
    echo["destination"] = echo_place(d, target_id);
    echo["time_mode"] = mode;
    echo["deadline"] = has_deadline ? Json(format_iso(deadline)) : Json(nullptr);
    echo["weather_used"] = wd.provided;

    // ---- data_freshness ----
    Json fresh;
    fresh["graph_version"] = g.version;
    if (!g.updated_at.empty()) fresh["graph_updated_at"] = g.updated_at;
    fresh["realtime_available"] = false;
    fresh["weather_source"] = wd.has_source ? Json(wd.source) : Json(nullptr);
    fresh["weather_valid_at"] = wd.has_valid_at ? Json(wd.valid_at) : Json(nullptr);

    // ---- warnings ----
    Json warnings = Json::array();
    warnings.push_back("结果不含实时数据（无实时到站/路况）");
    warnings.push_back("步行耗时与班次均为估算，未经实地实测");
    if (wd.provided) warnings.push_back("天气为请求传入的快照（规划器未实时查询）");
    else warnings.push_back("未提供天气数据，按晴好天气估算");

    Json out;
    out["schema_version"] = "0.2";
    out["status"] = "OK";
    out["generated_at"] = format_iso(now);
    out["request_echo"] = echo;
    out["weather"] = weather_json(wd);
    out["best_journey_id"] = journeys.empty() ? Json(nullptr) : Json("j-001");
    out["journeys"] = journeys;
    out["data_freshness"] = fresh;
    out["warnings"] = warnings;
    return out;
}

std::string run_impl(const Json& req, const std::string& graph_path) {
    Json err;
    ParsedRequest p;
    if (!parse_request(req, p, err)) return err.dump(2);
    Graph g;
    std::string gerr;
    if (!load_graph(graph_path, g, gerr)) {
        return make_error("PLANNER_ERROR", "PLANNER_ERROR", gerr, "").dump(2);
    }
    return plan_on_graph(p, g).dump(2);
}

}  // namespace

std::string error_response(const std::string& status, const std::string& code,
                           const std::string& message, const std::string& hint) {
    return make_error(status, code, message, hint).dump(2);
}

std::string run(const Json& request, const std::string& graph_path) {
    try {
        return run_impl(request, graph_path);
    } catch (const std::exception& e) {
        return make_error("PLANNER_ERROR", "PLANNER_ERROR",
                          std::string("规划器内部错误: ") + e.what(), "").dump(2);
    }
}

std::string run_with_graph(const Json& request, const Graph& g) {
    try {
        Json err;
        ParsedRequest p;
        if (!parse_request(request, p, err)) return err.dump();
        return plan_on_graph(p, g).dump();
    } catch (const std::exception& e) {
        return make_error("PLANNER_ERROR", "PLANNER_ERROR",
                          std::string("规划器内部错误: ") + e.what(), "").dump();
    }
}

}  // namespace wut
