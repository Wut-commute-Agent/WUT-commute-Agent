#pragma once
// 时间工具：内部统一用「距 1970-01-01T00:00:00Z 的分钟数」。
// 系统固定 Asia/Shanghai（+08:00，中国无夏令时），因此不引入时区数据库。

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <optional>
#include <string>

namespace wut {

using Minutes = std::int64_t;

// Howard Hinnant 的 civil 日期算法：公历日期 <-> 1970-01-01 天数。
inline std::int64_t days_from_civil(int y, unsigned m, unsigned d) {
    y -= static_cast<int>(m <= 2u);
    const int era = (y >= 0 ? y : y - 399) / 400;
    const unsigned yoe = static_cast<unsigned>(y - era * 400);
    const unsigned mp = (m > 2u) ? (m - 3u) : (m + 9u);
    const unsigned doy = (153u * mp + 2u) / 5u + d - 1u;
    const unsigned doe = yoe * 365u + yoe / 4u - yoe / 100u + doy;
    return static_cast<std::int64_t>(era) * 146097 + static_cast<std::int64_t>(doe) - 719468;
}

inline void civil_from_days(std::int64_t z, int& y, unsigned& m, unsigned& d) {
    z += 719468;
    const std::int64_t era = (z >= 0 ? z : z - 146096) / 146097;
    const unsigned doe = static_cast<unsigned>(z - era * 146097);
    const unsigned yoe = (doe - doe / 1460u + doe / 36524u - doe / 146096u) / 365u;
    const std::int64_t yy = static_cast<std::int64_t>(yoe) + era * 400;
    const unsigned doy = doe - (365u * yoe + yoe / 4u - yoe / 100u);
    const unsigned mp = (5u * doy + 2u) / 153u;
    d = doy - (153u * mp + 2u) / 5u + 1u;
    m = (mp < 10u) ? (mp + 3u) : (mp - 9u);
    y = static_cast<int>(yy + (m <= 2u ? 1 : 0));
}

// 解析 "YYYY-MM-DDTHH:MM:SS(+08:00|Z)"。缺时区时按 +08:00 处理。
inline std::optional<Minutes> parse_iso(const std::string& s) {
    int y = 0, mo = 0, d = 0, h = 0, mi = 0, se = 0;
    if (std::sscanf(s.c_str(), "%d-%d-%dT%d:%d:%d", &y, &mo, &d, &h, &mi, &se) != 6) {
        return std::nullopt;
    }
    if (mo < 1 || mo > 12 || d < 1 || d > 31 || h < 0 || h > 23 || mi < 0 || mi > 59) {
        return std::nullopt;
    }
    int offset_min = 8 * 60;
    if (s.size() > 19) {
        const char c = s[19];
        if (c == 'Z') {
            offset_min = 0;
        } else if (c == '+' || c == '-') {
            int oh = 0, om = 0;
            if (std::sscanf(s.c_str() + 19, "%*c%d:%d", &oh, &om) == 2) {
                offset_min = oh * 60 + om;
                if (c == '-') offset_min = -offset_min;
            }
        }
    }
    const Minutes local = days_from_civil(y, static_cast<unsigned>(mo), static_cast<unsigned>(d)) * 1440
                        + static_cast<Minutes>(h) * 60 + mi;
    return local - offset_min;
}

// 输出固定 +08:00 的 ISO 8601（秒固定为 00）。
inline std::string format_iso(Minutes utc) {
    const Minutes local = utc + 8 * 60;
    std::int64_t days = local / 1440;
    int rem = static_cast<int>(local % 1440);
    if (rem < 0) {
        rem += 1440;
        days -= 1;
    }
    int y = 0;
    unsigned m = 0, d = 0;
    civil_from_days(days, y, m, d);
    char buf[40];
    std::snprintf(buf, sizeof buf, "%04d-%02u-%02uT%02d:%02d:00+08:00",
                  y, m, d, rem / 60, rem % 60);
    return std::string(buf);
}

inline Minutes now_minutes() {
    const auto since = std::chrono::system_clock::now().time_since_epoch();
    return static_cast<Minutes>(std::chrono::duration_cast<std::chrono::minutes>(since).count());
}

}  // namespace wut
