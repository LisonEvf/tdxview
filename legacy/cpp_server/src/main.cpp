// tdx_server — semantic TDX-compatible service.
//
// The old design replayed a captured upstream response for an identical
// request forever.  This version decodes the query, reads/writes structured
// snapshots, and rebuilds the protocol response from those records.
//   * explicit past dates  -> finalized historical snapshots, no TTL
//   * today/live requests  -> short-TTL snapshots; expiry forces a refresh
// A cache miss/expiry fetches upstream once, parses its body into typed rows,
// stores those rows, and only then assembles the bytes returned to the client.
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>

#include "protocol.hpp"
#include "service.hpp"
#include "store.hpp"
#include "upstream.hpp"

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

using namespace tdx;

namespace {

std::mutex g_log_mutex;
std::atomic<bool> g_quiet{false};
std::atomic<bool> g_forward_ephemeral{false};
std::atomic<std::uint64_t> g_req_total{0};
std::atomic<std::uint64_t> g_passthrough{0};
std::atomic<std::uint64_t> g_passthrough_fail{0};
std::atomic<std::uint64_t> g_bytes_out{0};
std::atomic<std::uint64_t> g_conns_active{0};
std::mutex g_conn_slot_mu;
std::condition_variable g_conn_slot_cv;

std::string now_clock() {
    std::time_t tt = std::time(nullptr);
    std::tm tm{};
    localtime_s(&tm, &tt);
    char b[32];
    std::strftime(b, sizeof(b), "%H:%M:%S", &tm);
    return b;
}

template <typename... Args>
void log_line(Args&&... args) {
    std::lock_guard<std::mutex> lk(g_log_mutex);
    std::cout << "[" << now_clock() << "] ";
    ((std::cout << args), ...);
    std::cout << std::endl;
}

bool recv_exact(SOCKET s, std::uint8_t* buf, int len) {
    int got = 0;
    while (got < len) {
        int n = recv(s, reinterpret_cast<char*>(buf + got), len - got, 0);
        if (n <= 0) return false;
        got += n;
    }
    return true;
}

bool send_all(SOCKET s, const std::uint8_t* buf, std::size_t len) {
    std::size_t sent = 0;
    while (sent < len) {
        int n = send(s, reinterpret_cast<const char*>(buf + sent),
                     static_cast<int>(len - sent), 0);
        if (n <= 0) return false;
        sent += static_cast<std::size_t>(n);
    }
    return true;
}

std::string exe_dir() {
    char buf[MAX_PATH];
    DWORD n = GetModuleFileNameA(nullptr, buf, MAX_PATH);
    std::filesystem::path p(std::string(buf, n));
    return p.parent_path().string();
}

std::string find_duckdb_dll(const std::string& explicit_path) {
    if (!explicit_path.empty()) return explicit_path;
    std::vector<std::string> cands = {
        exe_dir() + "\\duckdb.dll",
        exe_dir() + "\\..\\third_party\\duckdb\\duckdb.dll",
        exe_dir() + "\\third_party\\duckdb\\duckdb.dll",
        "duckdb.dll",
        "cpp_server\\third_party\\duckdb\\duckdb.dll",
        "third_party\\duckdb\\duckdb.dll",
    };
    for (auto& c : cands) {
        DWORD attr = GetFileAttributesA(c.c_str());
        if (attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY)) return c;
    }
    return cands[0];
}

void handle_client(SOCKET sock, SemanticService* svc, UpstreamGateway* gw) {
    sockaddr_in peer{};
    int plen = sizeof(peer);
    getpeername(sock, reinterpret_cast<sockaddr*>(&peer), &plen);
    char ip[64] = "";
    inet_ntop(AF_INET, &peer.sin_addr, ip, sizeof(ip));
    if (!g_quiet.load()) log_line("client connected ", ip, ":", ntohs(peer.sin_port));

    for (;;) {
        std::uint8_t head[10];
        if (!recv_exact(sock, head, 10)) break;
        std::uint32_t customize = read_u32(head, 1);
        std::uint16_t b1 = read_u16(head + 6);
        std::uint16_t b2 = read_u16(head + 8);
        std::uint16_t body_len = b1 ? b1 : b2;
        Bytes body(body_len);
        if (body_len && !recv_exact(sock, body.data(), body_len)) break;
        if (body.size() < 2) continue;
        std::uint16_t msg_id = read_u16(body.data());
        Bytes raw(head, head + 10);
        raw.insert(raw.end(), body.begin(), body.end());
        g_req_total.fetch_add(1);

        Bytes out_body;
        std::string note;
        bool ok = false;

        const ExtraCodec* extra_codec = find_extra_codec(msg_id);
        if ((is_supported_msg(msg_id) || extra_codec) && g_forward_ephemeral.load()) {
            // Special bulk-backfill path. The backfill client parses and
            // persists canonical rows itself, so the server must not build a
            // per-request DuckDB snapshot for millions of requests.
            if (gw->enabled) {
                UpstreamReply ur;
                std::string error;
                if (gw->fetch(raw, msg_id, ur, error)) {
                    out_body = std::move(ur.body);
                    note = "bulk ephemeral proxy (client parses/persists; not cached)";
                    ok = true;
                } else {
                    log_line("BULK PROXY FAIL msg=0x", std::hex, msg_id, std::dec,
                             " err=", error);
                }
            }
        } else if (is_supported_msg(msg_id)) {
            QuerySpec spec;
            std::string error;
            if (!decode_query(raw, now_ms(), spec, error)) {
                log_line("REJECT msg=0x", std::hex, msg_id, std::dec, " err=", error);
            } else {
                ServiceReply reply = svc->handle(spec, raw);
                if (reply.ok) {
                    out_body = std::move(reply.body);
                    note = reply.note;
                    ok = true;
                    if (!g_quiet.load()) {
                        log_line("REQ msg=0x", std::hex, msg_id, std::dec,
                                 " -> ", note, " body=", out_body.size());
                    }
                } else {
                    log_line("SEMANTIC FAIL msg=0x", std::hex, msg_id, std::dec,
                             " err=", reply.error);
                }
            }
        } else if (extra_codec) {
            ServiceReply reply = svc->handle_extra(*extra_codec, raw);
            if (reply.ok) {
                out_body = std::move(reply.body);
                note = reply.note;
                ok = true;
                if (!g_quiet.load()) {
                    log_line("REQ msg=0x", std::hex, msg_id, std::dec,
                             " [", extra_codec->name, "] -> ", note,
                             " body=", out_body.size());
                }
            } else {
                log_line("PROTOCOL DOC FAIL msg=0x", std::hex, msg_id, std::dec,
                         " err=", reply.error);
            }
        } else {
            // Unsupported protocols are intentionally NOT cached: a changed or
            // time-sensitive message must never be answered with old bytes.
            ++g_passthrough;
            if (gw->enabled) {
                UpstreamReply ur;
                std::string error;
                if (gw->fetch(raw, msg_id, ur, error)) {
                    out_body = std::move(ur.body);
                    note = "pass-through (not cached, protocol has no semantic codec)";
                    ok = true;
                    if (!g_quiet.load()) {
                        log_line("REQ msg=0x", std::hex, msg_id, std::dec,
                                 " -> ", note);
                    }
                } else {
                    ++g_passthrough_fail;
                    log_line("PASSTHROUGH FAIL msg=0x", std::hex, msg_id, std::dec,
                             " err=", error);
                }
            }
        }

        if (!ok) out_body.clear();
        Bytes wire = build_wire_response(customize, msg_id, out_body);
        if (wire.empty()) {
            log_line("response body too large for 16-bit length msg=0x", std::hex, msg_id, std::dec);
            wire = build_wire_response(customize, msg_id, Bytes{});
        }
        g_bytes_out.fetch_add(wire.size());
        if (!send_all(sock, wire.data(), wire.size())) break;
    }
    closesocket(sock);
    {
        std::lock_guard<std::mutex> lk(g_conn_slot_mu);
        g_conns_active.fetch_sub(1);
    }
    g_conn_slot_cv.notify_one();
    if (!g_quiet.load()) log_line("client disconnected ", ip);
}

}  // namespace

int main(int argc, char** argv) {
    std::string parquet_root = "data\\warehouse\\2026_12_parquet";
    std::string state_db;
    std::string host = "127.0.0.1";
    int port = 17709;
    std::string dll_path;
    bool upstream_enabled = true;
    bool forward_ephemeral = false;
    bool stats = false;
    int stats_interval_sec = 0;
    double realtime_ttl_sec = 3.0;
    double reference_ttl_sec = 300.0;
    double reference_long_ttl_sec = 3600.0;
    double state_prune_interval_sec = 60.0;
    int max_connections = 256;
    std::string duckdb_memory_limit = "1GB";
    int upstream_timeout_ms = 5000;
    int upstream_pool_size = 4;
    int upstream_min_interval_ms = 100;
    int upstream_failure_cooldown_ms = 30000;
    int upstream_max_attempts = 2;
    bool std_targets_overridden = false;
    bool mac_targets_overridden = false;
    bool ex_targets_overridden = false;
    UpstreamGateway gw;

    auto append_upstream = [](std::vector<Target>& list, bool& overridden,
                              const std::string& value) -> bool {
        if (!overridden) {
            list.clear();
            overridden = true;
        }
        std::stringstream ss(value);
        std::string item;
        bool any = false;
        while (std::getline(ss, item, ',')) {
            const std::size_t first = item.find_first_not_of(" \t");
            const std::size_t last = item.find_last_not_of(" \t");
            if (first == std::string::npos) continue;
            item = item.substr(first, last - first + 1);
            Target t;
            if (!parse_target(item, t)) return false;
            list.push_back(t);
            any = true;
        }
        return any;
    };

    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        auto next = [&](std::string& dst) {
            if (i + 1 < argc) dst = argv[++i];
        };
        if (a == "--parquet-root") next(parquet_root);
        else if (a == "--state-db") next(state_db);
        else if (a == "--host") next(host);
        else if (a == "--port") { std::string v; next(v); if (!v.empty()) port = std::stoi(v); }
        else if (a == "--duckdb-dll") next(dll_path);
        else if (a == "--no-upstream") upstream_enabled = false;
        else if (a == "--forward-ephemeral") forward_ephemeral = true;
        else if (a == "--quiet") g_quiet.store(true);
        else if (a == "--stats-interval-sec") {
            std::string v; next(v); if (!v.empty()) stats_interval_sec = std::stoi(v);
        }
        else if (a == "--realtime-ttl-sec") {
            std::string v; next(v); if (!v.empty()) realtime_ttl_sec = std::stod(v);
        }
        else if (a == "--reference-ttl-sec") {
            std::string v; next(v); if (!v.empty()) reference_ttl_sec = std::stod(v);
        }
        else if (a == "--reference-long-ttl-sec") {
            std::string v; next(v); if (!v.empty()) reference_long_ttl_sec = std::stod(v);
        }
        else if (a == "--state-prune-interval-sec") {
            std::string v; next(v); if (!v.empty()) state_prune_interval_sec = std::stod(v);
        }
        else if (a == "--max-connections") {
            std::string v; next(v); if (!v.empty()) max_connections = std::stoi(v);
        }
        else if (a == "--duckdb-memory-limit") {
            next(duckdb_memory_limit);
        }
        else if (a == "--upstream-std" || a == "--upstream-mac" || a == "--upstream-ex") {
            std::string v; next(v);
            bool appended = false;
            if (a == "--upstream-std") appended = append_upstream(gw.std_targets, std_targets_overridden, v);
            else if (a == "--upstream-mac") appended = append_upstream(gw.mac_targets, mac_targets_overridden, v);
            else appended = append_upstream(gw.ex_targets, ex_targets_overridden, v);
            if (!appended) {
                std::cerr << "Bad upstream target: " << v << "\n";
                return 2;
            }
        }
        else if (a == "--upstream-timeout-ms") {
            std::string v; next(v); if (!v.empty()) upstream_timeout_ms = std::stoi(v);
        }
        else if (a == "--upstream-pool-size") {
            std::string v; next(v); if (!v.empty()) upstream_pool_size = std::stoi(v);
        }
        else if (a == "--upstream-min-interval-ms") {
            std::string v; next(v); if (!v.empty()) upstream_min_interval_ms = std::stoi(v);
        }
        else if (a == "--upstream-failure-cooldown-ms") {
            std::string v; next(v); if (!v.empty()) upstream_failure_cooldown_ms = std::stoi(v);
        }
        else if (a == "--upstream-max-attempts") {
            std::string v; next(v); if (!v.empty()) upstream_max_attempts = std::stoi(v);
        }
        else if (a == "--help" || a == "-h") {
            std::cout << "Usage: tdx_server.exe [--parquet-root <dir>] [--state-db <duckdb>]\n"
                         "  [--host 127.0.0.1] [--port 17709] [--realtime-ttl-sec 3]\n"
                         "  [--reference-ttl-sec 300] [--reference-long-ttl-sec 3600]\n"
                         "  [--state-prune-interval-sec 60] [--max-connections 256]\n"
                         "  [--duckdb-memory-limit 1GB]\n"
                         "  [--upstream-std h:p[,h:p...]] [--upstream-mac h:p[,h:p...]]\n"
                         "  [--upstream-ex h:p[,h:p...]] [--upstream-timeout-ms 5000]\n"
                         "  [--upstream-pool-size 4] [--upstream-min-interval-ms 100]\n"
                         "  [--upstream-failure-cooldown-ms 30000] [--upstream-max-attempts 2]\n"
                         "  [--no-upstream] [--quiet]\n"
                         "  [--forward-ephemeral]  bulk backfill only: proxy fresh bodies;\n"
                         "                         the client parses/persists, server does not cache\n"
                         "  [--stats-interval-sec N] [--duckdb-dll <path>]\n"
                         "Numeric time-series codecs: 0x0523 K-line, 0x0537 live tick chart,\n"
                         "  0x0feb historical tick chart, 0x0fb4 historical orders/minute.\n"
                         "Structured-document codecs: the remaining 54 data-query protocols\n"
                         "  from the legacy client are registered (see schema/protocol_coverage.csv).\n"
                         "Explicit past dates are finalized; live requests use TTL snapshots.\n"
                         "Content-based TTL tiers: live 3s, reference 300s, reference_long 3600s;\n"
                         "  0x124a is no-cache; 0x1218 is split by variant (belong-board reference,\n"
                         "  capital-flow live). Expired live rows are pruned every interval.\n"
                         "Upstream selection: per family, least-busy healthy endpoint, round-robin\n"
                         "  tie break, per-endpoint min-interval pacing, failover to another endpoint;\n"
                         "  a failed endpoint backs off (linear up to 8x cooldown). Option may repeat\n"
                         "  or use a comma-separated target list; first use replaces that default list.\n"
                         "Every successful response is parsed into typed rows or named JSON fields,\n"
                         "persisted, then rebuilt from that structure. Login/heartbeat/announcement/\n"
                         "file-stream control messages are passed through fresh and never cached.\n";
            return 0;
        }
        else {
            std::cerr << "Unknown argument: " << a << "\n";
            return 2;
        }
    }
    if (realtime_ttl_sec < 0.01) realtime_ttl_sec = 0.01;
    if (reference_ttl_sec < 0.01) reference_ttl_sec = 0.01;
    if (reference_long_ttl_sec < 0.01) reference_long_ttl_sec = 0.01;
    if (state_prune_interval_sec < 0.01 && state_prune_interval_sec != 0.0)
        state_prune_interval_sec = 0.01;
    if (max_connections < 1) max_connections = 1;
    if (max_connections > 65536) max_connections = 65536;
    if (upstream_pool_size < 1) upstream_pool_size = 1;
    if (upstream_pool_size > 32) upstream_pool_size = 32;
    if (upstream_min_interval_ms < 0) upstream_min_interval_ms = 0;
    if (upstream_failure_cooldown_ms < 0) upstream_failure_cooldown_ms = 0;
    if (upstream_max_attempts < 1) upstream_max_attempts = 1;
    if (upstream_max_attempts > 32) upstream_max_attempts = 32;

    std::filesystem::path root_abs = std::filesystem::absolute(parquet_root);
    parquet_root = root_abs.string();
    if (state_db.empty()) {
        state_db = (root_abs.parent_path() / "2026_12_semantic.duckdb").string();
    }

    std::string resolved_dll = find_duckdb_dll(dll_path);
    SemanticStore store(parquet_root, state_db, resolved_dll);
    std::string error;
    if (!store.open(error)) {
        std::cerr << "Semantic store open failed: " << error << "\n";
        return 2;
    }
    if (!duckdb_memory_limit.empty()) {
        if (!store.set_memory_limit(duckdb_memory_limit, error)) {
            std::cerr << "Semantic store memory_limit failed: " << error << "\n";
            return 2;
        }
    }

    gw.enabled = upstream_enabled;
    g_forward_ephemeral.store(forward_ephemeral);
    gw.timeout_ms = upstream_timeout_ms;
    gw.pool_size = upstream_pool_size;
    gw.min_interval_ms = upstream_min_interval_ms;
    gw.failure_cooldown_ms = upstream_failure_cooldown_ms;
    gw.max_attempts = upstream_max_attempts;
    if (!gw.initialize()) return 2;
    SemanticService svc(store, gw,
                        static_cast<std::int64_t>(realtime_ttl_sec * 1000.0),
                        static_cast<std::int64_t>(reference_ttl_sec * 1000.0),
                        static_cast<std::int64_t>(reference_long_ttl_sec * 1000.0));

    SOCKET ls = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (ls == INVALID_SOCKET) {
        std::cerr << "socket failed\n";
        return 2;
    }
    int yes = 1;
    setsockopt(ls, SOL_SOCKET, SO_REUSEADDR, reinterpret_cast<char*>(&yes), sizeof(yes));
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(static_cast<unsigned short>(port));
    if (inet_pton(AF_INET, host.c_str(), &addr.sin_addr) != 1) {
        std::cerr << "bad host: " << host << "\n";
        closesocket(ls);
        return 2;
    }
    if (bind(ls, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) == SOCKET_ERROR) {
        std::cerr << "bind failed on " << host << ":" << port
                  << " error=" << WSAGetLastError() << "\n";
        closesocket(ls);
        return 2;
    }
    if (listen(ls, SOMAXCONN) == SOCKET_ERROR) {
        std::cerr << "listen failed\n";
        closesocket(ls);
        return 2;
    }
    log_line("semantic TDX service listening on ", host, ":", port);
    log_line("  state DB: ", state_db, " ; parquet root: ", parquet_root);
    log_line("  realtime TTL ms: ", static_cast<long long>(realtime_ttl_sec * 1000.0),
             " ; reference TTL ms: ", static_cast<long long>(reference_ttl_sec * 1000.0),
             " ; reference_long TTL ms: ", static_cast<long long>(reference_long_ttl_sec * 1000.0),
             " ; upstream: ", upstream_enabled ? "ON" : "OFF");
    log_line("  max downstream connections: ", max_connections,
             " ; state prune interval sec: ", state_prune_interval_sec,
             " ; duckdb memory limit: ", duckdb_memory_limit.empty() ? "default" : duckdb_memory_limit);
    log_line("  upstream targets: std=", gw.std_targets.size(), " mac=", gw.mac_targets.size(),
             " ex=", gw.ex_targets.size(), " ; pool per endpoint=", gw.pool_size,
             " ; min interval ms=", gw.min_interval_ms,
             " ; failure cooldown ms=", gw.failure_cooldown_ms,
             " ; max attempts=", gw.max_attempts);
    log_line("  data protocols: 4 numeric-series + ", extra_codec_ids().size(),
             " structured-document codecs");
    if (forward_ephemeral) {
        log_line("  forward-ephemeral ON: semantic store bypass; bulk client owns parsing/storage");
    }
    log_line("  cached path is parse -> structured store -> rebuild; control/files are fresh pass-through only");

    if (stats_interval_sec > 0) {
        stats = true;
        std::thread([&svc, stats_interval_sec, upstream_enabled]() {
            std::uint64_t prev_req = 0;
            for (;;) {
                std::this_thread::sleep_for(std::chrono::seconds(stats_interval_sec));
                std::uint64_t req = g_req_total.load();
                log_line("STATS req=", req, " qps=", req - prev_req,
                         " semantic_hit=", svc.semantic_hits.load(),
                         " semantic_miss=", svc.semantic_misses.load(),
                         " refresh_ok=", svc.refresh_ok.load(),
                         " refresh_fail=", svc.refresh_fail.load(),
                         " parse_fail=", svc.parse_fail.load(),
                         " passthrough=", g_passthrough.load(),
                         " upstream=", upstream_enabled ? "on" : "off",
                         " conns=", g_conns_active.load(),
                         " bytes_out=", g_bytes_out.load());
                prev_req = req;
            }
        }).detach();
    }
    (void)stats;

    if (state_prune_interval_sec > 0.0) {
        std::thread([&store, state_prune_interval_sec]() {
            for (;;) {
                std::this_thread::sleep_for(std::chrono::duration<double>(state_prune_interval_sec));
                std::string prune_error;
                const std::size_t removed = store.prune_expired(now_ms(), prune_error);
                if (removed > 0 && !g_quiet.load()) {
                    log_line("PRUNE expired non-finalized rows: ", removed);
                }
                if (!prune_error.empty()) {
                    log_line("PRUNE FAILED: ", prune_error);
                }
            }
        }).detach();
    }

    for (;;) {
        SOCKET c = accept(ls, nullptr, nullptr);
        if (c == INVALID_SOCKET) {
            if (WSAGetLastError() == WSAEINTR) break;
            continue;
        }
        {
            std::unique_lock<std::mutex> lk(g_conn_slot_mu);
            g_conn_slot_cv.wait(lk, [max_connections] {
                return g_conns_active.load() <
                       static_cast<std::uint64_t>(max_connections);
            });
            g_conns_active.fetch_add(1);
        }
        std::thread(handle_client, c, &svc, &gw).detach();
    }
    closesocket(ls);
    gw.close();
    return 0;
}
