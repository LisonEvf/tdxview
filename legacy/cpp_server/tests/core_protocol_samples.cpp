// Roundtrip the four numeric-series codecs over real captured bodies.
//
// Input lines (from stdin): <msg_id decimal> <request_hex> <response_body_hex>
// Lines starting with '#' or empty are ignored.
//
// For HistoryOrders and the TickChart families the upstream may encode a zero
// varint as negative zero (0x40).  re-encoding canonicalises that to 0x00, so
// the primary assertion is structural equality after parse(build(parse(body)))
// rather than byte equality.  KLine must additionally be byte exact.
#include "protocol.hpp"

#include <iostream>
#include <string>
#include <vector>

using namespace tdx;

namespace {

bool same_tick_points(const std::vector<TickPoint>& a,
                      const std::vector<TickPoint>& b) {
    if (a.size() != b.size()) return false;
    for (std::size_t i = 0; i < a.size(); ++i) {
        if (a[i].price_delta != b[i].price_delta) return false;
        if (a[i].avg_delta != b[i].avg_delta) return false;
        if (a[i].volume_delta != b[i].volume_delta) return false;
        if (a[i].price != b[i].price) return false;
        if (a[i].avg_price != b[i].avg_price) return false;
        if (a[i].volume != b[i].volume) return false;
    }
    return true;
}

bool same_history_orders(const HistoryOrdersBody& a,
                         const HistoryOrdersBody& b) {
    if (a.pre_close != b.pre_close) return false;
    if (a.points.size() != b.points.size()) return false;
    for (std::size_t i = 0; i < a.points.size(); ++i) {
        if (a.points[i].price_delta != b.points[i].price_delta) return false;
        if (a.points[i].avg_delta != b.points[i].avg_delta) return false;
        if (a.points[i].volume_delta != b.points[i].volume_delta) return false;
        if (a.points[i].last_raw != b.points[i].last_raw) return false;
        if (a.points[i].avg_scaled != b.points[i].avg_scaled) return false;
    }
    return true;
}

bool same_kline(const KlineBody& a, const KlineBody& b) {
    if (a.bars.size() != b.bars.size()) return false;
    for (std::size_t i = 0; i < a.bars.size(); ++i) {
        const KlineBar& x = a.bars[i];
        const KlineBar& y = b.bars[i];
        if (x.date_num != y.date_num) return false;
        if (x.open_raw != y.open_raw || x.close_raw != y.close_raw ||
            x.high_raw != y.high_raw || x.low_raw != y.low_raw) return false;
        if (x.volume != y.volume || x.amount != y.amount) return false;
        if (x.up_count != y.up_count || x.down_count != y.down_count) return false;
        if (x.has_counts != y.has_counts) return false;
    }
    return true;
}

}  // namespace

int main() {
    std::string line;
    long long checked = 0, byte_exact = 0, bad = 0;
    long long per_kind[4] = {0, 0, 0, 0};
    while (std::getline(std::cin, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::size_t a = line.find(' ');
        if (a == std::string::npos) {
            std::cerr << "bad test line (no request separator)\n";
            ++bad;
            continue;
        }
        std::size_t b = line.find(' ', a + 1);
        if (b == std::string::npos) {
            std::cerr << "bad test line (no body separator)\n";
            ++bad;
            continue;
        }
        unsigned int msg = static_cast<unsigned int>(std::stoul(line.substr(0, a)));
        Bytes req = from_hex(line.substr(a + 1, b - a - 1));
        Bytes body = from_hex(line.substr(b + 1));
        ++checked;
        std::string error;
        Bytes rebuilt;
        bool semantic_ok = false;
        bool is_byte_exact = false;

        if (msg == 0x0523) {
            ++per_kind[0];
            QuerySpec spec;
            if (!decode_query_raw(req, spec, error)) {
                std::cerr << "KLine request decode failed: " << error << "\n";
                ++bad;
                continue;
            }
            KlineBody first, second;
            if (!parse_kline(body, spec.period, first, error)) {
                std::cerr << "KLine parse failed (period=" << spec.period
                          << "): " << error << "\n";
                ++bad;
                continue;
            }
            rebuilt = build_kline(first, spec.period);
            if (parse_kline(rebuilt, spec.period, second, error)) {
                semantic_ok = same_kline(first, second);
            } else {
                std::cerr << "KLine rebuilt parse failed: " << error << "\n";
            }
            is_byte_exact = (rebuilt == body);
        } else if (msg == 0x0537) {
            ++per_kind[1];
            TickBody first, second;
            if (!parse_tick_chart(body, first, error)) {
                std::cerr << "TickChart parse failed: " << error << "\n";
                ++bad;
                continue;
            }
            rebuilt = build_tick_chart(first);
            if (parse_tick_chart(rebuilt, second, error)) {
                semantic_ok = first.count == second.count &&
                              first.header2 == second.header2 &&
                              same_tick_points(first.points, second.points);
            }
            is_byte_exact = (rebuilt == body);
        } else if (msg == 0x0feb) {
            ++per_kind[2];
            HistoryTickBody first, second;
            if (!parse_history_tick_chart(body, first, error)) {
                std::cerr << "HistoryTickChart parse failed: " << error << "\n";
                ++bad;
                continue;
            }
            rebuilt = build_history_tick_chart(first);
            if (parse_history_tick_chart(rebuilt, second, error)) {
                semantic_ok = first.count == second.count &&
                              first.header2 == second.header2 &&
                              first.header3 == second.header3 &&
                              same_tick_points(first.points, second.points);
            }
            is_byte_exact = (rebuilt == body);
        } else if (msg == 0x0fb4) {
            ++per_kind[3];
            HistoryOrdersBody first, second;
            if (!parse_history_orders(body, first, error)) {
                std::cerr << "HistoryOrders parse failed: " << error << "\n";
                ++bad;
                continue;
            }
            rebuilt = build_history_orders(first);
            if (parse_history_orders(rebuilt, second, error)) {
                semantic_ok = same_history_orders(first, second);
            }
            is_byte_exact = (rebuilt == body);
        } else {
            std::cerr << "not a core numeric-series msg_id: " << msg << "\n";
            ++bad;
            continue;
        }

        if (!semantic_ok) {
            std::cerr << "core sample semantic mismatch msg=0x" << std::hex << msg
                      << std::dec << " body=" << body.size()
                      << " rebuilt=" << rebuilt.size() << "\n";
            ++bad;
        }
        if (is_byte_exact) ++byte_exact;
    }
    std::cout << "core protocol samples checked=" << checked
              << " byte_exact=" << byte_exact << " bad=" << bad
              << " (KLine=" << per_kind[0] << " TickChart=" << per_kind[1]
              << " HistoryTickChart=" << per_kind[2]
              << " HistoryOrders=" << per_kind[3] << ")\n";
    return bad ? 1 : 0;
}
