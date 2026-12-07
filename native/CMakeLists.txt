cmake_minimum_required(VERSION 3.16)
project(safetyhoop_ranger_mini LANGUAGES C CXX)

set(UGV_SDK_SOURCE "" CACHE PATH "Path to the AgileX ugv_sdk source tree")
if(NOT EXISTS "${UGV_SDK_SOURCE}/src/protocol_v2/agilex_msg_parser_v2.c")
    message(FATAL_ERROR "Set UGV_SDK_SOURCE to an AgileX ugv_sdk checkout")
endif()
add_executable(ranger-mini-v3 ranger_mini.cpp
    "${UGV_SDK_SOURCE}/src/protocol_v2/agilex_msg_parser_v2.c")
target_include_directories(ranger-mini-v3 PRIVATE "${UGV_SDK_SOURCE}/include" "${UGV_SDK_SOURCE}/src")
target_compile_features(ranger-mini-v3 PRIVATE cxx_std_17)
install(TARGETS ranger-mini-v3 RUNTIME DESTINATION bin)
