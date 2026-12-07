cmake_minimum_required(VERSION 3.16)
project(ts-fmod-plugin VERSION 3.2.1 LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# Vendored MinHook (BSD-2-Clause) static library for patch-independent fmodstudio.dll parameter hooking
add_library(minhook STATIC
    third_party/minhook/src/buffer.c
    third_party/minhook/src/hook.c
    third_party/minhook/src/trampoline.c
    third_party/minhook/src/hde/hde64.c
)
target_include_directories(minhook PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}/third_party/minhook/include
    ${CMAKE_CURRENT_SOURCE_DIR}/third_party/minhook/src
)
if(MSVC)
    set_property(TARGET minhook PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
endif()

add_library(ts-fmod-plugin SHARED
    src/pch.cpp
    src/config.cpp
    src/fmod_event.cpp
    src/fmod_hook.cpp
    src/fmod_manager.cpp
    src/dllmain.cpp
    src/ts-fmod-plugin.rc
    ts-fmod-plugin.def
)

target_include_directories(ts-fmod-plugin PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/inc
    ${CMAKE_CURRENT_SOURCE_DIR}/src
)

target_compile_definitions(ts-fmod-plugin PRIVATE
    TSFMODPLUGIN_EXPORTS
    _CRT_SECURE_NO_WARNINGS
    NOMINMAX
    WIN32_LEAN_AND_MEAN
)

if(MSVC)
    target_precompile_headers(ts-fmod-plugin PRIVATE src/pch.h)
    target_compile_options(ts-fmod-plugin PRIVATE /W3 /permissive- /utf-8)
    set_property(TARGET ts-fmod-plugin PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
    target_link_libraries(ts-fmod-plugin PRIVATE
        minhook
        "${CMAKE_CURRENT_SOURCE_DIR}/lib/fmod_vc.lib"
        "${CMAKE_CURRENT_SOURCE_DIR}/lib/fmodstudio_vc.lib"
        ole32
        user32
    )
else()
    target_link_libraries(ts-fmod-plugin PRIVATE
        minhook
        "${CMAKE_CURRENT_SOURCE_DIR}/lib/fmod_vc.lib"
        "${CMAKE_CURRENT_SOURCE_DIR}/lib/fmodstudio_vc.lib"
        ole32
        user32
    )
    set_target_properties(ts-fmod-plugin PROPERTIES PREFIX "")
endif()

set_target_properties(ts-fmod-plugin PROPERTIES
    OUTPUT_NAME "ts-fmod-plugin"
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/compiled"
    RUNTIME_OUTPUT_DIRECTORY_RELEASE "${CMAKE_CURRENT_SOURCE_DIR}/compiled"
    RUNTIME_OUTPUT_DIRECTORY_DEBUG "${CMAKE_CURRENT_SOURCE_DIR}/compiled"
)
