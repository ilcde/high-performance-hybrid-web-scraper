#include "scraper_core.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <iomanip>
#include <mutex>
#include <optional>
#include <random>
#include <sstream>
#include <string_view>
#include <thread>

#include <cpr/cpr.h>

namespace hybrid_scraper {
namespace {

constexpr int kRequestTimeoutMs = 15000;

bool starts_with(std::string_view value, std::string_view prefix) {
    return value.size() >= prefix.size() && value.substr(0, prefix.size()) == prefix;
}

bool is_supported_url(std::string_view url) {
    return starts_with(url, "http://") || starts_with(url, "https://");
}

std::string thread_id_to_string() {
    std::ostringstream stream;
    stream << std::this_thread::get_id();
    return stream.str();
}

std::string json_escape(const std::string& value) {
    std::ostringstream escaped;

    for (const unsigned char ch : value) {
        switch (ch) {
            case '"':
                escaped << "\\\"";
                break;
            case '\\':
                escaped << "\\\\";
                break;
            case '\b':
                escaped << "\\b";
                break;
            case '\f':
                escaped << "\\f";
                break;
            case '\n':
                escaped << "\\n";
                break;
            case '\r':
                escaped << "\\r";
                break;
            case '\t':
                escaped << "\\t";
                break;
            default:
                if (ch < 0x20) {
                    escaped << "\\u" << std::hex << std::setw(4) << std::setfill('0') << static_cast<int>(ch)
                            << std::dec << std::setfill(' ');
                } else {
                    escaped << static_cast<char>(ch);
                }
                break;
        }
    }

    return escaped.str();
}

cpr::Header build_headers(const std::string& cookie, const std::string& user_agent) {
    const std::string effective_user_agent = user_agent.empty()
                                                 ? "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                                   "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
                                                 : user_agent;

    cpr::Header headers{
        {"User-Agent", effective_user_agent},
        {"Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"},
        {"Accept-Language", "en-US,en;q=0.9"},
        {"Cache-Control", "no-cache"},
        {"Pragma", "no-cache"},
        {"Sec-Fetch-Dest", "document"},
        {"Sec-Fetch-Mode", "navigate"},
        {"Sec-Fetch-Site", "none"},
        {"Sec-Ch-Ua", "\"Google Chrome\";v=\"123\", \"Not:A-Brand\";v=\"8\", \"Chromium\";v=\"123\""},
        {"Sec-Ch-Ua-Mobile", "?0"},
        {"Sec-Ch-Ua-Platform", "\"Windows\""},
    };

    if (!cookie.empty()) {
        headers.insert({"Cookie", cookie});
    }

    return headers;
}

cpr::SslOptions build_ssl_options() {
#if SUPPORT_TLSv1_3
    return cpr::Ssl(cpr::ssl::TLSv1_3{});
#elif SUPPORT_TLSv1_2
    return cpr::Ssl(cpr::ssl::TLSv1_2{});
#else
    return cpr::Ssl(cpr::ssl::TLSv1{});
#endif
}

void configure_session_protocol(cpr::Session& session) {
#if LIBCURL_VERSION_NUM >= 0x072F00
    session.SetHttpVersion(cpr::HttpVersion{cpr::HttpVersionCode::VERSION_2_0_TLS});
#elif LIBCURL_VERSION_NUM >= 0x072100
    session.SetHttpVersion(cpr::HttpVersion{cpr::HttpVersionCode::VERSION_2_0});
#endif
    session.SetSslOptions(build_ssl_options());
}

cpr::Response perform_get_request(
    const std::string& url,
    const std::string& cookie,
    const std::string& user_agent,
    const std::string& proxy
) {
    cpr::Session session;
    session.SetUrl(cpr::Url{url});
    session.SetHeader(build_headers(cookie, user_agent));
    session.SetTimeout(cpr::Timeout{kRequestTimeoutMs});
    session.SetRedirect(cpr::Redirect{true});
    configure_session_protocol(session);

    if (!proxy.empty()) {
        session.SetProxies(cpr::Proxies{{"http", proxy}, {"https", proxy}});
    }

    return session.Get();
}

void apply_jitter_delay(int delay_ms) {
    if (delay_ms <= 0) {
        return;
    }

    const int min_delay = (std::max)(0, static_cast<int>(delay_ms * 0.8));
    const int max_delay = (std::max)(min_delay, static_cast<int>(delay_ms * 1.2));

    thread_local std::mt19937 rng(std::random_device{}());
    std::uniform_int_distribution<int> distribution(min_delay, max_delay);
    std::this_thread::sleep_for(std::chrono::milliseconds(distribution(rng)));
}

ScrapeResult scrape_one_url(
    const std::string& url,
    const std::string& cookie,
    const std::string& user_agent,
    std::size_t input_index,
    std::size_t worker_id,
    const std::string& proxy,
    int delay_ms
) {
    const auto started = std::chrono::steady_clock::now();

    ScrapeResult result;
    result.input_index = input_index;
    result.url = url;
    result.thread_id = thread_id_to_string();
    result.worker_id = worker_id;

    if (!is_supported_url(url)) {
        const auto finished = std::chrono::steady_clock::now();
        result.status_code = 0;
        result.html_snippet = "";
        result.elapsed_ms = std::chrono::duration_cast<std::chrono::milliseconds>(finished - started).count();
        result.success = false;
        result.error = "URL must start with http:// or https://.";
        return result;
    }

    try {
        apply_jitter_delay(delay_ms);

        const auto response = perform_get_request(url, cookie, user_agent, proxy);

        const auto finished = std::chrono::steady_clock::now();
        result.status_code = response.status_code;
        result.html_snippet = response.text;
        result.elapsed_ms = std::chrono::duration_cast<std::chrono::milliseconds>(finished - started).count();

        if (response.error.code != cpr::ErrorCode::OK) {
            result.success = false;
            result.error = response.error.message.empty() ? "HTTP request failed." : response.error.message;
            if (!proxy.empty()) {
                result.error += " Proxy used: " + proxy;
            }
            return result;
        }

        result.success = response.status_code >= 200 && response.status_code < 400;
        if (!result.success) {
            result.error = "HTTP status " + std::to_string(response.status_code);
            if (!proxy.empty()) {
                result.error += " Proxy used: " + proxy;
            }
        }
    } catch (const std::exception& exc) {
        const auto finished = std::chrono::steady_clock::now();
        result.status_code = 0;
        result.html_snippet = "";
        result.elapsed_ms = std::chrono::duration_cast<std::chrono::milliseconds>(finished - started).count();
        result.success = false;
        result.error = exc.what();
    } catch (...) {
        const auto finished = std::chrono::steady_clock::now();
        result.status_code = 0;
        result.html_snippet = "";
        result.elapsed_ms = std::chrono::duration_cast<std::chrono::milliseconds>(finished - started).count();
        result.success = false;
        result.error = "Unknown native scraping error.";
    }

    return result;
}

std::string serialize_results_to_json(
    const std::vector<ScrapeResult>& results,
    std::size_t worker_count,
    std::size_t proxy_count,
    int delay_ms
) {
    std::ostringstream json;
    json << "{\"results\":[";

    for (std::size_t i = 0; i < results.size(); ++i) {
        const auto& result = results[i];
        if (i > 0) {
            json << ',';
        }

        json << '{'
             << "\"url\":\"" << json_escape(result.url) << "\","
             << "\"status_code\":" << result.status_code << ','
             << "\"html_snippet\":\"" << json_escape(result.html_snippet) << "\","
             << "\"elapsed_ms\":" << result.elapsed_ms << ','
             << "\"thread_id\":\"" << json_escape(result.thread_id) << "\","
             << "\"worker_id\":" << result.worker_id << ','
             << "\"success\":" << (result.success ? "true" : "false") << ','
             << "\"error\":\"" << json_escape(result.error) << "\""
             << '}';
    }

    json << "],\"meta\":{"
         << "\"count\":" << results.size() << ','
         << "\"worker_count\":" << worker_count << ','
         << "\"proxy_count\":" << proxy_count << ','
         << "\"delay_ms\":" << (std::max)(0, delay_ms) << ','
         << "\"engine\":\"cpp17-cpr-http-swarm\","
         << "\"timeout_ms\":" << kRequestTimeoutMs
         << "}}";

    return json.str();
}

}  // namespace

std::string scrape_urls_to_json(
    const std::vector<std::string>& urls,
    const std::string& cookie,
    const std::string& user_agent,
    const std::vector<std::string>& proxies,
    int delay_ms
) {
    if (urls.empty()) {
        return "{\"results\":[],\"meta\":{\"count\":0,\"worker_count\":0,\"proxy_count\":0,\"delay_ms\":0,\"engine\":\"cpp17-cpr-http-swarm\",\"timeout_ms\":15000}}";
    }

    const auto hardware_workers = (std::max)(1U, std::thread::hardware_concurrency());
    const auto worker_count = (std::min)(urls.size(), static_cast<std::size_t>(hardware_workers));

    std::atomic<std::size_t> next_index{0};
    std::mutex results_mutex;
    std::vector<std::optional<ScrapeResult>> results(urls.size());
    std::vector<std::thread> workers;
    workers.reserve(worker_count);

    for (std::size_t worker_id = 0; worker_id < worker_count; ++worker_id) {
        workers.emplace_back([&, worker_id]() {
            while (true) {
                const std::size_t index = next_index.fetch_add(1);
                if (index >= urls.size()) {
                    break;
                }

                const std::string proxy = proxies.empty() ? "" : proxies[worker_id % proxies.size()];
                auto result = scrape_one_url(
                    urls[index],
                    cookie,
                    user_agent,
                    index,
                    worker_id,
                    proxy,
                    delay_ms
                );
                std::lock_guard<std::mutex> lock(results_mutex);
                results[index] = std::move(result);
            }
        });
    }

    for (auto& worker : workers) {
        if (worker.joinable()) {
            worker.join();
        }
    }

    std::vector<ScrapeResult> ordered_results;
    ordered_results.reserve(results.size());

    for (auto& result : results) {
        if (result.has_value()) {
            ordered_results.push_back(std::move(result.value()));
        }
    }

    std::sort(
        ordered_results.begin(),
        ordered_results.end(),
        [](const ScrapeResult& left, const ScrapeResult& right) {
            return left.input_index < right.input_index;
        }
    );

    return serialize_results_to_json(ordered_results, worker_count, proxies.size(), delay_ms);
}

}  // namespace hybrid_scraper
