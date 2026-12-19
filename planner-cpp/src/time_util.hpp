#pragma once
// 时间工具：内部统一用「距 1970-01-01T00:00:00Z 的分钟数」（整数）。
// 系统固定 Asia/Shanghai（+08:00，中国无夏令时），因此不引入时区数据库。
// 与 tools/planner_reference.py 的日期/时间算法逐位一致（纯整数运算，不依赖本机时区）。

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

inline bool is_leap_year(int y) {
    return (y % 4 == 0 && y % 100 != 0) || (y % 400 == 0);
}

inline int days_in_month(int y, int m) {
    static const int kDays[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    if (m < 1 || m > 12) return 0;
    if (m == 2 && is_leap_year(y)) return 29;
    return kDays[m - 1];
}

// 把绝对分钟（UTC）拆成本地（+08:00）日序号与当日分钟。
inline std::int64_t local_day_index(Minutes utc) {
    const Minutes local = utc + 8 * 60;
    std::int64_t d = local / 1440;
    if (local % 1440 < 0) d -= 1;
    return d;
}

inline int local_minute_of_day(Minutes utc) {
    const Minutes local = utc + 8 * 60;
    int rem = static_cast<int>(local % 1440);
    if (rem < 0) rem += 1440;
    return rem;
}

// ISO 星期：周一=1 … 周日=7（1970-01-01 是周四=4）。
inline int iso_weekday(std::int64_t day_index) {
    int w = static_cast<int>((day_index + 3) % 7);
    if (w < 0) w += 7;
    return w + 1;
}

inline std::string format_hhmm(Minutes utc) {
    const int rem = local_minute_of_day(utc);
    char buf[16];
    std::snprintf(buf, sizeof buf, "%02d:%02d", rem / 60, rem % 60);
    return std::string(buf);
}

// 解析 "YYYY-MM-DDTHH:MM[:SS[.fraction]][Z|+HH:MM|-HH:MM]"。
// 缺时区按 +08:00 处理；秒/小数秒被忽略（取整到分钟，向下截断）。
inline std::optional<Minutes> parse_iso(const std::string& s) {
    auto digits = [&s](std::size_t pos, std::size_t n, int& out) -> bool {
        if (pos + n > s.size()) return false;
        int v = 0;
        for (std::size_t i = 0; i < n; ++i) {
            const char c = s[pos + i];
            if (c < '0' || c > '9') return false;
            v = v * 10 + (c - '0');
        }
        out = v;
        return true;
    };
    if (s.size() < 16) return std::nullopt;
    int y = 0, mo = 0, d = 0, h = 0, mi = 0;
    if (!digits(0, 4, y) || s[4] != '-' || !digits(5, 2, mo) || s[7] != '-'
        || !digits(8, 2, d) || s[10] != 'T' || !digits(11, 2, h) || s[13] != ':'
        || !digits(14, 2, mi)) {
        return std::nullopt;
    }
    std::size_t p = 16;
    if (p < s.size() && s[p] == ':') {
        int se = 0;
        if (!digits(p + 1, 2, se) || se > 59) return std::nullopt;
        p += 3;
        if (p < s.size() && s[p] == '.') {
            ++p;
            const std::size_t start = p;
            while (p < s.size() && s[p] >= '0' && s[p] <= '9') ++p;
            if (p == start) return std::nullopt;
        }
    }
    int offset_min = 8 * 60;
    if (p < s.size()) {
        if (s[p] == 'Z' && p + 1 == s.size()) {
            offset_min = 0;
        } else if ((s[p] == '+' || s[p] == '-') && p + 6 == s.size() && s[p + 3] == ':') {
            int oh = 0, om = 0;
            if (!digits(p + 1, 2, oh) || !digits(p + 4, 2, om)) return std::nullopt;
            if (oh > 23 || om > 59) return std::nullopt;
            offset_min = oh * 60 + om;
            if (s[p] == '-') offset_min = -offset_min;
        } else {
            return std::nullopt;
        }
    }
    if (y < 1 || y > 9999 || mo < 1 || mo > 12 || d < 1 || d > days_in_month(y, mo)
        || h > 23 || mi > 59) {
        return std::nullopt;
    }
    const std::int64_t days = days_from_civil(y, static_cast<unsigned>(mo), static_cast<unsigned>(d));
    return days * 1440 + static_cast<Minutes>(h) * 60 + mi - offset_min;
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
