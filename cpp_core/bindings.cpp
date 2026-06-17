#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include "scraper_core.hpp"

namespace py = pybind11;

PYBIND11_MODULE(cpp_scraper, m) {
    m.doc() = "High-performance C++ scraper core exposed to Python";

    m.def(
        "scrape_urls",
        [](
            const std::vector<std::string>& urls,
            const std::string& cookie,
            const std::string& user_agent,
            const std::vector<std::string>& proxies,
            int delay_ms
        ) {
            py::gil_scoped_release release;
            return hybrid_scraper::scrape_urls_to_json(urls, cookie, user_agent, proxies, delay_ms);
        },
        py::arg("urls"),
        py::arg("cookie"),
        py::arg("user_agent"),
        py::arg("proxies"),
        py::arg("delay_ms"),
        "Scrape URLs in parallel using cpr, optional proxies, and request jitter."
    );
}
