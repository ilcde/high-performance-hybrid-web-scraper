#pragma once

#include <cstddef>
#include <string>
#include <vector>

namespace hybrid_scraper {

struct ScrapeResult {
    std::size_t input_index{};
    std::string url;
    long status_code{};
    std::string html_snippet;
    long long elapsed_ms{};
    std::string thread_id;
    std::size_t worker_id{};
    bool success{};
    std::string error;
};

std::string scrape_urls_to_json(
    const std::vector<std::string>& urls,
    const std::string& cookie,
    const std::string& user_agent,
    const std::vector<std::string>& proxies,
    int delay_ms
);

}  // namespace hybrid_scraper
