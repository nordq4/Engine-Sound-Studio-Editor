// pch.h: Precompiled header for TS-Sound-Studio FMOD telemetry plugin
// Based on ts-fmod-plugin (MIT License, Copyright (c) 2020 dariowouters)
// Enhanced for TS-Sound-Studio (Copyright (c) 2026 nordq4) — Pure SCS Telemetry SDK, MP-safe.

#ifndef PCH_H
#define PCH_H

#ifndef _CRT_SECURE_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#endif

#ifndef NOMINMAX
#define NOMINMAX
#endif

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <combaseapi.h>
#include <shlobj.h>

#include <algorithm>
#include <atomic>
#include <cassert>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <memory>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

#include "fmod/fmod_studio.hpp"
#include "fmod/fmod_errors.h"

#include "scssdk/scssdk_telemetry.h"
#include "scssdk/eurotrucks2/scssdk_telemetry_eut2.h"
#include "scssdk/amtrucks/scssdk_telemetry_ats.h"

#include "common.h"
#include "config.h"
#include "game_memory.h"
#include "shared_acoustics.h"
#include "fmod_hook.h"
#include "fmod_event.h"
#include "fmod_manager.h"

#endif // PCH_H
