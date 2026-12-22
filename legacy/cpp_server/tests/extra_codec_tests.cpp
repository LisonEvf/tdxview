#include "extra_codecs.hpp"
#include "mini_json.hpp"

#include <iostream>
#include <string>
#include <vector>

using namespace tdx;

int main(int argc, char** argv) {
    if (argc > 1 && std::string(argv[1]) == "--list") {
        std::vector<std::uint16_t> ids = extra_codec_ids();
        for (std::uint16_t id : ids) {
            const ExtraCodec* codec = find_extra_codec(id);
            std::cout << std::hex << id << std::dec << "\t" << codec->name << "\n";
        }
        std::cout << "extra codecs: " << ids.size() << "\n";
        return 0;
    }
    // Content-based TTL classification (a pure mapping check; the integration
    // test additionally proves the configured TTLs actually expire).
    int ttl_bad = 0;
    auto expect_ttl = [&](std::uint16_t id, ExtraTtlClass want, const Bytes& raw) {
        if (extra_ttl_class(id, raw) != want) {
            std::cerr << "TTL class mismatch for 0x" << std::hex << id << std::dec
                      << " got " << extra_ttl_class_name(extra_ttl_class(id, raw))
                      << " want " << extra_ttl_class_name(want) << "\n";
            ++ttl_bad;
        }
    };
    expect_ttl(0x044e, ExtraTtlClass::Reference, {});
    expect_ttl(0x1231, ExtraTtlClass::Reference, {});
    expect_ttl(0x0010, ExtraTtlClass::ReferenceLong, {});
    expect_ttl(0x000f, ExtraTtlClass::ReferenceLong, {});
    expect_ttl(0x124a, ExtraTtlClass::NoCache, {});
    expect_ttl(0x0537, ExtraTtlClass::Live, {});
    expect_ttl(0x1218, ExtraTtlClass::Live, Bytes{2});
    expect_ttl(0x1218, ExtraTtlClass::Reference, Bytes{1});
    if (ttl_bad) return 1;
    std::string line;
    int checked = 0, bad = 0;
    while (std::getline(std::cin, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::size_t a = line.find(' ');
        std::size_t b = (a == std::string::npos) ? std::string::npos : line.find(' ', a + 1);
        if (a == std::string::npos || b == std::string::npos) {
            std::cerr << "bad test line\n";
            ++bad;
            continue;
        }
        unsigned int msg = static_cast<unsigned int>(std::stoul(line.substr(0, a)));
        std::string req_hex = line.substr(a + 1, b - a - 1);
        std::string body_hex = line.substr(b + 1);
        Bytes req;
        if (req_hex != "-") req = from_hex(req_hex);
        Bytes body = from_hex(body_hex);
        const ExtraCodec* codec = find_extra_codec(static_cast<std::uint16_t>(msg));
        if (!codec) {
            std::cerr << "no codec for 0x" << std::hex << msg << std::dec << "\n";
            ++bad;
            continue;
        }
        try {
            Json doc;
            std::string error;
            if (!codec->parse(req, body, doc, error)) {
                std::cerr << codec->name << " parse failed: " << error << "\n";
                ++bad;
                continue;
            }
            std::string dumped = json_dump(doc);
            Json reparsed;
            if (!json_parse(dumped, reparsed, error)) {
                std::cerr << codec->name << " JSON roundtrip failed: " << error << "\n";
                ++bad;
                continue;
            }
            Bytes built;
            if (!codec->build(req, reparsed, built, error)) {
                std::cerr << codec->name << " build failed: " << error << "\n";
                ++bad;
                continue;
            }
            ++checked;
            if (built != body) {
                std::cerr << codec->name << " body mismatch original=" << body.size()
                          << " rebuilt=" << built.size() << "\n";
                ++bad;
            }
        } catch (const std::exception& e) {
            std::cerr << codec->name << " exception: " << e.what() << "\n";
            ++bad;
        }
    }
    std::cout << "extra codec samples checked=" << checked << " bad=" << bad << "\n";
    return bad ? 1 : 0;
}
