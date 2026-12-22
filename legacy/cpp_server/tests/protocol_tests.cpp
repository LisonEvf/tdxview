#include "protocol.hpp"

#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <string>
#include <vector>

using namespace tdx;

static int failures = 0;
#define CHECK(x) do { if (!(x)) { ++failures; std::cerr << "CHECK failed at line " << __LINE__ << ": " #x "\n"; } } while (0)

static Bytes make_raw_request(std::uint16_t msg_id, const Bytes& payload_after_msg,
                              std::uint32_t customize = 0x11223344u) {
    Bytes body;
    put_u16(body, msg_id);
    body.insert(body.end(), payload_after_msg.begin(), payload_after_msg.end());
    Bytes out;
    out.push_back(0x0c);
    put_u32(out, customize);
    out.push_back(1);
    put_u16(out, static_cast<std::uint16_t>(body.size()));
    put_u16(out, static_cast<std::uint16_t>(body.size()));
    out.insert(out.end(), body.begin(), body.end());
    return out;
}

static void test_varints() {
    const std::vector<std::int64_t> vals = {0, 1, 63, 64, 127, 128, 16383, 16384,
                                            123456789, -1, -63, -64, -123456789,
                                            1000000000000LL};
    for (auto v : vals) {
        Bytes b;
        write_varint(b, v);
        std::size_t pos = 0;
        std::int64_t got = 0;
        CHECK(read_varint(b, pos, got));
        CHECK(got == v);
        CHECK(pos == b.size());
    }
}

static void test_history_orders() {
    HistoryOrdersBody in;
    in.pre_close = 9.5f;
    for (int i = 0; i < 3; ++i) {
        HistoryOrderPoint p;
        p.price_delta = (i == 0 ? 100 : (i == 1 ? 20 : -30));
        p.avg_delta = (i == 0 ? 5 : (i == 1 ? 10 : -2));
        p.volume_delta = 100 + i;
        in.points.push_back(p);
    }
    Bytes body = build_history_orders(in);
    HistoryOrdersBody out;
    std::string err;
    CHECK(parse_history_orders(body, out, err));
    CHECK(out.points.size() == 3);
    CHECK(out.pre_close == 9.5f);
    CHECK(out.points[0].last_raw == 100);
    CHECK(out.points[1].last_raw == 120);
    CHECK(out.points[2].last_raw == 90);
    CHECK(out.points[0].avg_scaled == 10005);
    CHECK(out.points[1].avg_scaled == 10015);
    CHECK(out.points[2].avg_scaled == 10013);
    CHECK(build_history_orders(out) == body);
}

static void test_tick_chart() {
    TickBody in;
    in.header2 = 7;
    for (int i = 0; i < 3; ++i) {
        TickPoint p;
        p.price_delta = (i == 0 ? 100 : (i == 1 ? 10 : -5));
        p.avg_delta = (i == 0 ? 1000 : (i == 1 ? 10 : -5));
        p.volume_delta = i + 1;
        in.points.push_back(p);
    }
    Bytes body = build_tick_chart(in);
    TickBody out;
    std::string err;
    CHECK(parse_tick_chart(body, out, err));
    CHECK(out.header2 == 7);
    CHECK(out.points.size() == 3);
    CHECK(out.points[0].price == 100);
    CHECK(out.points[1].price == 110);
    CHECK(out.points[2].price == 95);
    CHECK(out.points[0].avg_price == 1000);
    CHECK(out.points[1].avg_price == 1010);
    CHECK(out.points[2].avg_price == 995);
    CHECK(out.points[2].volume == 3);
    CHECK(build_tick_chart(out) == body);
}

static void test_history_tick_chart() {
    HistoryTickBody in;
    in.header2 = 123;
    in.header3 = 456;
    for (int i = 0; i < 2; ++i) {
        TickPoint p;
        p.price_delta = (i == 0 ? 200 : 10);
        p.avg_delta = (i == 0 ? 2000 : 10);
        p.volume_delta = 20 + i;
        in.points.push_back(p);
    }
    Bytes body = build_history_tick_chart(in);
    HistoryTickBody out;
    std::string err;
    CHECK(parse_history_tick_chart(body, out, err));
    CHECK(out.header2 == 123);
    CHECK(out.header3 == 456);
    CHECK(out.points.size() == 2);
    CHECK(out.points[0].price == 200);
    CHECK(out.points[1].price == 210);
    CHECK(build_history_tick_chart(out) == body);
}

static void test_kline() {
    KlineBody in;
    for (int i = 0; i < 2; ++i) {
        KlineBar b;
        b.date_num = 20261218 + i;
        b.open_raw = 5000 + i * 10;
        b.close_raw = 5010 + i * 10;
        b.high_raw = 5020 + i * 10;
        b.low_raw = 4990 + i * 10;
        b.volume = 12345.5f;
        b.amount = 67890.25f;
        b.up_count = 1 + i;
        b.down_count = 2 + i;
        b.has_counts = true;
        in.bars.push_back(b);
    }
    Bytes body = build_kline(in, 4);
    KlineBody out;
    std::string err;
    CHECK(parse_kline(body, 4, out, err));
    CHECK(out.bars.size() == 2);
    CHECK(out.bars[0].open_raw == 5000);
    CHECK(out.bars[1].close_raw == 5020);
    CHECK(out.bars[1].has_counts);
    CHECK(out.bars[1].up_count == 2);
    CHECK(out.bars[1].down_count == 3);
    CHECK(build_kline(out, 4) == body);

    // No optional count tails also parses.
    KlineBody no_tail;
    KlineBar b;
    b.date_num = 20261218;
    b.open_raw = 1; b.close_raw = 2; b.high_raw = 3; b.low_raw = 0;
    b.volume = 1.0f; b.amount = 2.0f;
    no_tail.bars.push_back(b);
    Bytes nt = build_kline(no_tail, 4);
    KlineBody nt_out;
    CHECK(parse_kline(nt, 4, nt_out, err));
    CHECK(nt_out.bars.size() == 1);
}

static void test_requests() {
    Bytes payload;
    put_u16(payload, 0);           // SZ
    for (char c : std::string("000001")) payload.push_back(static_cast<std::uint8_t>(c));
    put_u16(payload, 12);          // start
    put_u16(payload, 321);         // count
    Bytes raw = make_raw_request(0x0537, payload);
    QuerySpec s;
    std::string err;
    if (!decode_query_raw(raw, s, err)) std::cerr << "decode tick error: " << err << "\n";
    CHECK(static_cast<bool>(decode_query_raw(raw, s, err)));
    CHECK(s.kind == QueryKind::TickChart);
    CHECK(s.market_key == "CN.SZ");
    CHECK(s.code == "000001");
    CHECK(s.start == 12 && s.count == 321);
    CHECK(decode_query(raw, now_ms(), s, err));
    CHECK(!s.historical);
    CHECK(s.trade_date == shanghai_date(now_ms()));

    // Historical TickChart request: negative date.
    Bytes hp;
    put_i32(hp, -20261218);
    hp.push_back(0);
    hp.push_back('0'); hp.push_back('0'); hp.push_back('0'); hp.push_back('0');
    hp.push_back('0'); hp.push_back('1');
    Bytes hraw = make_raw_request(0x0feb, hp);
    QuerySpec hs;
    CHECK(decode_query(hraw, now_ms(), hs, err));
    CHECK(hs.kind == QueryKind::HistoryTickChart);
    CHECK(hs.trade_date == "2026-12-18");
    CHECK(hs.historical == (hs.trade_date < shanghai_date(now_ms())));

    // HistoryOrders today vs old.
    auto make_hist = [](int date, std::uint8_t m) {
        Bytes b;
        put_u32(b, date);
        b.push_back(m);
        b.push_back('0'); b.push_back('0'); b.push_back('0'); b.push_back('0');
        b.push_back('0'); b.push_back('1');
        return make_raw_request(0x0fb4, b);
    };
    QuerySpec today;
    CHECK(decode_query(make_hist(20261221, 1), now_ms(), today, err));
    CHECK(today.kind == QueryKind::HistoryOrders);
    CHECK(today.market_key == "CN.SH");
    CHECK(today.historical == (today.trade_date < shanghai_date(now_ms())));
    QuerySpec old;
    CHECK(decode_query(make_hist(20200102, 0), now_ms(), old, err));
    CHECK(old.historical);

    // K-line: market(2) code(6) period/times/start/count/adjust + reserved 8.
    Bytes kp;
    put_u16(kp, 0); // SZ
    for (char c : std::string("000009")) kp.push_back(static_cast<std::uint8_t>(c));
    put_u16(kp, 4); put_u16(kp, 1); put_u16(kp, 0); put_u16(kp, 20); put_u16(kp, 0);
    for (int i = 0; i < 8; ++i) kp.push_back(0);
    QuerySpec ks;
    if (!decode_query_raw(make_raw_request(0x0523, kp), ks, err))
        std::cerr << "decode kline error: " << err << " raw=" << to_hex(make_raw_request(0x0523, kp)) << "\n";
    CHECK(decode_query(make_raw_request(0x0523, kp), now_ms(), ks, err));
    CHECK(ks.kind == QueryKind::KLine);
    CHECK(ks.code == "000009" && ks.period == 4 && ks.start == 0 && ks.count == 20);
    CHECK(!ks.historical);
}

static void test_wire() {
    Bytes body = {1, 2, 3};
    Bytes w = build_wire_response(0xdeadbeefu, 0x0523, body);
    CHECK(w.size() == 19);
    CHECK(read_u32(w.data()) == 0x0074cbb1u);
    CHECK(read_u32(w.data(), 5) == 0xdeadbeefu);
    CHECK(read_u16(w.data() + 10) == 0x0523);
    CHECK(read_u16(w.data() + 12) == 3 && read_u16(w.data() + 14) == 3);
}

int main() {
    test_varints();
    test_history_orders();
    test_tick_chart();
    test_history_tick_chart();
    test_kline();
    test_requests();
    test_wire();
    if (failures) {
        std::cerr << failures << " protocol checks failed\n";
        return 1;
    }
    std::cout << "protocol tests OK\n";
    return 0;
}
