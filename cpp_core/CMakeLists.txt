cmake_minimum_required(VERSION 3.24)

project(high_performance_hybrid_web_scraper LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(PYBIND11_FINDPYTHON ON)

if(MSVC)
    set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>DLL")
endif()

if(NOT DEFINED pybind11_DIR)
    message(FATAL_ERROR "pybind11_DIR is required. Run python -m pybind11 --cmakedir and pass -Dpybind11_DIR=<path>.")
endif()

find_package(Python3 COMPONENTS Interpreter Development.Module REQUIRED)
find_package(pybind11 CONFIG REQUIRED)

include(FetchContent)

set(BUILD_SHARED_LIBS OFF CACHE BOOL "" FORCE)
set(CPR_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(CPR_BUILD_TESTS_SSL OFF CACHE BOOL "" FORCE)
set(CPR_BUILD_TESTS_PROXY OFF CACHE BOOL "" FORCE)
set(CPR_BUILD_TESTS_PROXY_SSL OFF CACHE BOOL "" FORCE)
set(CPR_BUILD_TESTS_COVERAGE OFF CACHE BOOL "" FORCE)
set(CPR_USE_SYSTEM_CURL OFF CACHE BOOL "" FORCE)
set(CURL_ZLIB OFF CACHE STRING "" FORCE)

set(CPR_LOCAL_SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/_deps/cpr-src")
set(CURL_LOCAL_SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/_deps/curl-src")

if(EXISTS "${CURL_LOCAL_SOURCE_DIR}/CMakeLists.txt")
    message(STATUS "Using local curl source: ${CURL_LOCAL_SOURCE_DIR}")
    set(FETCHCONTENT_SOURCE_DIR_CURL "${CURL_LOCAL_SOURCE_DIR}" CACHE PATH "" FORCE)
endif()

if(EXISTS "${CPR_LOCAL_SOURCE_DIR}/CMakeLists.txt")
    message(STATUS "Using local cpr source: ${CPR_LOCAL_SOURCE_DIR}")
    FetchContent_Declare(
        cpr
        SOURCE_DIR "${CPR_LOCAL_SOURCE_DIR}"
    )
else()
    FetchContent_Declare(
        cpr
        GIT_REPOSITORY https://github.com/libcpr/cpr.git
        GIT_TAG 1.11.2
    )
endif()

FetchContent_MakeAvailable(cpr)

if(MSVC)
    set(_HYBRID_MSVC_RUNTIME "MultiThreaded$<$<CONFIG:Debug>:Debug>DLL")
    foreach(_target cpr libcurl_static libcurl_object)
        if(TARGET ${_target})
            set_property(TARGET ${_target} PROPERTY MSVC_RUNTIME_LIBRARY "${_HYBRID_MSVC_RUNTIME}")
        endif()
    endforeach()
endif()

pybind11_add_module(
    cpp_scraper
    bindings.cpp
    scraper_core.cpp
)

target_include_directories(cpp_scraper PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(cpp_scraper PRIVATE cpr::cpr)
target_compile_definitions(cpp_scraper PRIVATE NOMINMAX WIN32_LEAN_AND_MEAN)

if(MSVC)
    set_property(TARGET cpp_scraper PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>DLL")
endif()

if(MSVC)
    target_compile_options(cpp_scraper PRIVATE /W4 /permissive-)
else()
    target_compile_options(cpp_scraper PRIVATE -Wall -Wextra -Wpedantic)
endif()

set(NATIVE_OUTPUT_DIR "${CMAKE_BINARY_DIR}/native")
set_target_properties(
    cpp_scraper
    PROPERTIES
        LIBRARY_OUTPUT_DIRECTORY "${NATIVE_OUTPUT_DIR}"
        RUNTIME_OUTPUT_DIRECTORY "${NATIVE_OUTPUT_DIR}"
        ARCHIVE_OUTPUT_DIRECTORY "${NATIVE_OUTPUT_DIR}"
)

foreach(CONFIG_TYPE Debug Release RelWithDebInfo MinSizeRel)
    string(TOUPPER "${CONFIG_TYPE}" CONFIG_TYPE_UPPER)
    set_target_properties(
        cpp_scraper
        PROPERTIES
            LIBRARY_OUTPUT_DIRECTORY_${CONFIG_TYPE_UPPER} "${NATIVE_OUTPUT_DIR}"
            RUNTIME_OUTPUT_DIRECTORY_${CONFIG_TYPE_UPPER} "${NATIVE_OUTPUT_DIR}"
            ARCHIVE_OUTPUT_DIRECTORY_${CONFIG_TYPE_UPPER} "${NATIVE_OUTPUT_DIR}"
    )
endforeach()
