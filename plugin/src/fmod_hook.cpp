#include "pch.h"
#include "fmod_hook.h"

#include <MinHook.h>
#include <atomic>
#include <cctype>
#include <cmath>
#include <cstring>
#include <mutex>
#include <sstream>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace fmod_hook
{
    namespace
    {
        enum class param_kind_t : uint8_t
        {
            other = 0,
            wnd_left = 1,
            wnd_right = 2,
            cabin_out = 3
        };

        // Original function pointer types (x64 Windows ABI)
        using fn_c_set_by_name_t = FMOD_RESULT(F_API*)(void*, const char*, float, FMOD_BOOL);
        using fn_c_set_by_id_t = FMOD_RESULT(F_API*)(void*, FMOD_STUDIO_PARAMETER_ID, float, FMOD_BOOL);
        using fn_c_set_by_ids_t = FMOD_RESULT(F_API*)(void*, const FMOD_STUDIO_PARAMETER_ID*, float*, int, FMOD_BOOL);
        using fn_c_sys_update_t = FMOD_RESULT(F_API*)(void*);

        using fn_cpp_set_by_name_t = FMOD_RESULT(F_API*)(void*, const char*, float, bool);
        using fn_cpp_set_by_id_t = FMOD_RESULT(F_API*)(void*, FMOD_STUDIO_PARAMETER_ID, float, bool);
        using fn_cpp_set_by_ids_t = FMOD_RESULT(F_API*)(void*, const FMOD_STUDIO_PARAMETER_ID*, float*, int, bool);
        using fn_cpp_sys_update_t = FMOD_RESULT(F_API*)(void*);

        // Direct FMOD Studio C API helpers (resolved from loaded fmodstudio.dll, never hooked)
        using fn_get_desc_by_id_t = FMOD_RESULT(F_API*)(void*, FMOD_STUDIO_PARAMETER_ID, FMOD_STUDIO_PARAMETER_DESCRIPTION*);
        using fn_get_desc_by_name_t = FMOD_RESULT(F_API*)(void*, const char*, FMOD_STUDIO_PARAMETER_DESCRIPTION*);
        using fn_get_param_by_name_t = FMOD_RESULT(F_API*)(void*, const char*, float*, float*);
        using fn_get_bus_by_id_t = FMOD_RESULT(F_API*)(void*, const FMOD_GUID*, void**);
        using fn_get_bus_t = FMOD_RESULT(F_API*)(void*, const char*, void**);
        using fn_bus_set_mute_t = FMOD_RESULT(F_API*)(void*, FMOD_BOOL);
        using fn_bus_get_paused_t = FMOD_RESULT(F_API*)(void*, FMOD_BOOL*);

        fn_c_set_by_name_t g_orig_c_set_by_name = nullptr;
        fn_c_set_by_id_t g_orig_c_set_by_id = nullptr;
        fn_c_set_by_ids_t g_orig_c_set_by_ids = nullptr;
        fn_c_sys_update_t g_orig_c_sys_update = nullptr;

        fn_cpp_set_by_name_t g_orig_cpp_set_by_name = nullptr;
        fn_cpp_set_by_id_t g_orig_cpp_set_by_id = nullptr;
        fn_cpp_set_by_ids_t g_orig_cpp_set_by_ids = nullptr;
        fn_cpp_sys_update_t g_orig_cpp_sys_update = nullptr;

        fn_get_desc_by_id_t g_fn_get_desc_by_id = nullptr;
        fn_get_desc_by_name_t g_fn_get_desc_by_name = nullptr;
        fn_get_param_by_name_t g_fn_get_param_by_name = nullptr;
        fn_get_bus_by_id_t g_fn_get_bus_by_id = nullptr;
        fn_get_bus_t g_fn_get_bus = nullptr;
        fn_bus_set_mute_t g_fn_bus_set_mute = nullptr;
        fn_bus_get_paused_t g_fn_bus_get_paused = nullptr;

        scs_log_t g_log = nullptr;
        std::atomic<bool> g_installed{false};
        std::atomic<void*> g_plugin_system{nullptr};

        // Captured real values from ETS2/ATS FMOD Studio
        std::atomic<bool> g_active{false};
        std::atomic<bool> g_game_audio_paused{false};
        std::atomic<float> g_wnd_left{0.0f};
        std::atomic<float> g_wnd_right{0.0f};
        std::atomic<float> g_cabin_out{0.0f};
        std::atomic<uint32_t> g_hit_count{0};

        // Direct stock FMOD bus muting state (updated exclusively on ETS2's FMOD update thread)
        std::atomic<uint32_t> g_desired_stock_mute_mask{0u};
        std::atomic<uint32_t> g_applied_stock_mute_mask{0u};

        struct game_bus_entry_t
        {
            uint32_t mask_bit = 0;
            const char* guid_str = nullptr;
            const char* path = nullptr;
            void* bus = nullptr;
        };

        std::mutex g_bus_mutex;
        void* g_bus_cache_system = nullptr;
        void* g_bus_outside = nullptr;
        void* g_bus_outside_ext = nullptr;
        std::vector<game_bus_entry_t> g_stock_buses;

        // Lock-free fast-path parameter IDs (0 = unresolved yet)
        std::atomic<uint64_t> g_id_wnd_left{0};
        std::atomic<uint64_t> g_id_wnd_right{0};
        std::atomic<uint64_t> g_id_cabin_out{0};
        std::atomic<void*> g_last_game_system{nullptr};

        std::mutex g_cache_mutex;
        std::unordered_map<uint64_t, param_kind_t> g_id_cache;

        // Prevent double-interception when C API thunk internally calls C++ API (or vice versa)
        thread_local int t_hook_depth = 0;

        struct depth_guard_t
        {
            int depth;
            depth_guard_t() : depth(++t_hook_depth) {}
            ~depth_guard_t() { --t_hook_depth; }
            bool is_outermost() const { return depth == 1; }
        };

        inline uint64_t pack_param_id(const FMOD_STUDIO_PARAMETER_ID id)
        {
            return (static_cast<uint64_t>(id.data1) << 32) | static_cast<uint64_t>(id.data2);
        }

        bool iequals(const char* a, const char* b)
        {
            if (a == nullptr || b == nullptr) return false;
            while (*a && *b)
            {
                if (std::tolower(static_cast<unsigned char>(*a)) != std::tolower(static_cast<unsigned char>(*b)))
                {
                    return false;
                }
                ++a;
                ++b;
            }
            return *a == '\0' && *b == '\0';
        }

        param_kind_t classify_name(const char* name)
        {
            if (name == nullptr || *name == '\0') return param_kind_t::other;
            if (iequals(name, "wnd_left")) return param_kind_t::wnd_left;
            if (iequals(name, "wnd_right")) return param_kind_t::wnd_right;
            if (iequals(name, "cabin_out")) return param_kind_t::cabin_out;
            return param_kind_t::other;
        }

        void log_bound_param(const char* name, const FMOD_STUDIO_PARAMETER_ID id)
        {
            if (g_log == nullptr) return;
            std::ostringstream oss;
            oss << "[TS-Sound-Studio] FMOD Hook bound game parameter '" << name << "' (0x"
                << std::hex << id.data1 << ":0x" << id.data2 << ")";
            g_log(SCS_LOG_TYPE_message, oss.str().c_str());
        }

        void* resolve_game_bus(void* game_sys, const char* guid_str, const char* path)
        {
            if (game_sys == nullptr) return nullptr;
            void* bus = nullptr;
            if (g_fn_get_bus_by_id != nullptr && guid_str != nullptr)
            {
                const FMOD_GUID guid = common::get_guid(guid_str);
                if (g_fn_get_bus_by_id(game_sys, &guid, &bus) == FMOD_OK && bus != nullptr)
                {
                    return bus;
                }
            }
            if (g_fn_get_bus != nullptr && path != nullptr)
            {
                if (g_fn_get_bus(game_sys, path, &bus) == FMOD_OK && bus != nullptr)
                {
                    return bus;
                }
            }
            return nullptr;
        }

        void init_stock_bus_table_locked(void* game_sys)
        {
            g_bus_cache_system = game_sys;
            g_bus_outside = nullptr;
            g_bus_outside_ext = nullptr;
            g_applied_stock_mute_mask.store(0u, std::memory_order_release);
            g_stock_buses = {
                {STOCK_MUTE_ENGINE,   "{227ad6ae-7787-4c93-9cf8-207435ebe965}", "bus:/outside/exterior/truck_engine",   nullptr},
                {STOCK_MUTE_EXHAUST,  "{a6fea95d-53c2-4734-b208-9d68bbd9a825}", "bus:/outside/exterior/truck_exhaust",  nullptr},
                {STOCK_MUTE_TURBO,    "{a6c1b930-360b-4c27-b5cc-26255a50f1f9}", "bus:/outside/exterior/truck_turbo",    nullptr},
                {STOCK_MUTE_EFFECTS,  "{d8d9330a-e2b2-4b37-816d-f0109b428471}", "bus:/outside/exterior/truck_effects",  nullptr},
                {STOCK_MUTE_INTERIOR, "{7fe623a8-a2f0-4ba8-ad2a-9cad68432851}", "bus:/cabin/interior",                  nullptr},
                {STOCK_MUTE_ENV,      "{0b954e93-6f9f-4ef0-852e-bab956b95778}", "bus:/outside/exterior/world",          nullptr},
                {STOCK_MUTE_ENV,      "{3b6c255e-e912-4f17-ab09-c1af4251cb96}", "bus:/outside/unprocessed/ambient",     nullptr},
                {STOCK_MUTE_NAV,      "{336d263c-bbdc-49d3-8fab-77bf34f88544}", "bus:/game/navigation",                 nullptr},
            };
        }

        // Executed strictly on ETS2/ATS's own FMOD Studio update thread!
        void sync_game_buses_on_update(void* game_sys)
        {
            if (game_sys == nullptr) return;
            std::lock_guard<std::mutex> lock(g_bus_mutex);

            if (g_bus_cache_system != game_sys || g_stock_buses.empty())
            {
                init_stock_bus_table_locked(game_sys);
            }

            // 1. Check whether ETS2/ATS itself paused its world/outside audio buses (Escape, СТО, Map, Garage, Convoy menu)
            if (g_bus_outside == nullptr)
            {
                g_bus_outside = resolve_game_bus(game_sys, "{6d587f30-8142-44d2-917b-cbabedb2aa82}", "bus:/outside");
            }
            if (g_bus_outside_ext == nullptr)
            {
                g_bus_outside_ext = resolve_game_bus(game_sys, "{5bddde98-7604-4833-81d7-df0b307a4295}", "bus:/outside/exterior");
            }

            bool world_paused = false;
            if (g_fn_bus_get_paused != nullptr)
            {
                FMOD_BOOL p = 0;
                if (g_bus_outside != nullptr && g_fn_bus_get_paused(g_bus_outside, &p) == FMOD_OK && p != 0)
                {
                    world_paused = true;
                }
                else if (g_bus_outside_ext != nullptr && g_fn_bus_get_paused(g_bus_outside_ext, &p) == FMOD_OK && p != 0)
                {
                    world_paused = true;
                }
            }
            g_game_audio_paused.store(world_paused, std::memory_order_release);

            // 2. Surgically mute ONLY the requested stock game buses in live memory — never touches config_local.cfg!
            if (g_fn_bus_set_mute == nullptr) return;

            const uint32_t desired = g_desired_stock_mute_mask.load(std::memory_order_acquire);
            const uint32_t prev_applied = g_applied_stock_mute_mask.load(std::memory_order_acquire);
            uint32_t new_applied = 0u;

            for (auto& entry : g_stock_buses)
            {
                const bool want_mute = (desired & entry.mask_bit) != 0u;
                const bool was_muted = (prev_applied & entry.mask_bit) != 0u;
                if (!want_mute && !was_muted) continue;

                if (entry.bus == nullptr)
                {
                    entry.bus = resolve_game_bus(game_sys, entry.guid_str, entry.path);
                }
                if (entry.bus == nullptr) continue;

                if (want_mute)
                {
                    if (g_fn_bus_set_mute(entry.bus, 1) == FMOD_OK)
                    {
                        new_applied |= entry.mask_bit;
                    }
                }
                else if (was_muted)
                {
                    // Cleanly release mute ONCE when disabled/unloaded/F8-muted so stock game audio returns instantly!
                    g_fn_bus_set_mute(entry.bus, 0);
                }
            }

            if (new_applied != prev_applied)
            {
                g_applied_stock_mute_mask.store(new_applied, std::memory_order_release);
                if (g_log != nullptr)
                {
                    std::ostringstream oss;
                    oss << "[TS-Sound-Studio] Direct FMOD stock-bus replace mask: 0x"
                        << std::hex << new_applied << " (config_local.cfg untouched)";
                    g_log(SCS_LOG_TYPE_message, oss.str().c_str());
                }
            }
        }

        void warm_game_system_ids(void* game_sys)
        {
            if (game_sys == nullptr) return;
            if (g_last_game_system.load(std::memory_order_acquire) == game_sys &&
                g_id_wnd_left.load(std::memory_order_relaxed) != 0 &&
                g_id_wnd_right.load(std::memory_order_relaxed) != 0 &&
                g_id_cabin_out.load(std::memory_order_relaxed) != 0)
            {
                return;
            }

            std::lock_guard<std::mutex> lock(g_cache_mutex);
            const bool new_sys = (g_last_game_system.load(std::memory_order_relaxed) != game_sys);
            if (new_sys)
            {
                g_id_cache.clear();
                g_id_wnd_left.store(0, std::memory_order_relaxed);
                g_id_wnd_right.store(0, std::memory_order_relaxed);
                g_id_cabin_out.store(0, std::memory_order_relaxed);
                g_last_game_system.store(game_sys, std::memory_order_release);
            }

            auto try_resolve = [&](const char* name, param_kind_t kind, std::atomic<uint64_t>& slot, std::atomic<float>& val_slot) {
                if (slot.load(std::memory_order_relaxed) != 0) return;
                if (g_fn_get_desc_by_name != nullptr)
                {
                    FMOD_STUDIO_PARAMETER_DESCRIPTION desc{};
                    if (g_fn_get_desc_by_name(game_sys, name, &desc) == FMOD_OK)
                    {
                        const uint64_t key = pack_param_id(desc.id);
                        if (key != 0)
                        {
                            slot.store(key, std::memory_order_release);
                            g_id_cache[key] = kind;
                            log_bound_param(name, desc.id);
                        }
                    }
                }
                if (new_sys && g_fn_get_param_by_name != nullptr)
                {
                    float cur_val = 0.0f;
                    float final_val = 0.0f;
                    if (g_fn_get_param_by_name(game_sys, name, &cur_val, &final_val) == FMOD_OK && std::isfinite(cur_val))
                    {
                        val_slot.store(std::clamp(cur_val, 0.0f, 1.0f), std::memory_order_release);
                        g_active.store(true, std::memory_order_release);
                    }
                }
            };

            try_resolve("wnd_left", param_kind_t::wnd_left, g_id_wnd_left, g_wnd_left);
            try_resolve("wnd_right", param_kind_t::wnd_right, g_id_wnd_right, g_wnd_right);
            try_resolve("cabin_out", param_kind_t::cabin_out, g_id_cabin_out, g_cabin_out);
        }

        param_kind_t classify_id(void* game_sys, const FMOD_STUDIO_PARAMETER_ID id)
        {
            const uint64_t key = pack_param_id(id);
            if (key == 0) return param_kind_t::other;

            if (key == g_id_wnd_left.load(std::memory_order_acquire)) return param_kind_t::wnd_left;
            if (key == g_id_wnd_right.load(std::memory_order_acquire)) return param_kind_t::wnd_right;
            if (key == g_id_cabin_out.load(std::memory_order_acquire)) return param_kind_t::cabin_out;

            warm_game_system_ids(game_sys);

            if (key == g_id_wnd_left.load(std::memory_order_acquire)) return param_kind_t::wnd_left;
            if (key == g_id_wnd_right.load(std::memory_order_acquire)) return param_kind_t::wnd_right;
            if (key == g_id_cabin_out.load(std::memory_order_acquire)) return param_kind_t::cabin_out;

            std::lock_guard<std::mutex> lock(g_cache_mutex);
            const auto it = g_id_cache.find(key);
            if (it != g_id_cache.end())
            {
                return it->second;
            }

            param_kind_t kind = param_kind_t::other;
            if (g_fn_get_desc_by_id != nullptr && game_sys != nullptr)
            {
                FMOD_STUDIO_PARAMETER_DESCRIPTION desc{};
                if (g_fn_get_desc_by_id(game_sys, id, &desc) == FMOD_OK && desc.name != nullptr)
                {
                    kind = classify_name(desc.name);
                    if (kind == param_kind_t::wnd_left)
                    {
                        g_id_wnd_left.store(key, std::memory_order_release);
                        log_bound_param("wnd_left", id);
                    }
                    else if (kind == param_kind_t::wnd_right)
                    {
                        g_id_wnd_right.store(key, std::memory_order_release);
                        log_bound_param("wnd_right", id);
                    }
                    else if (kind == param_kind_t::cabin_out)
                    {
                        g_id_cabin_out.store(key, std::memory_order_release);
                        log_bound_param("cabin_out", id);
                    }
                }
            }

            g_id_cache[key] = kind;
            return kind;
        }

        // Capture real game window/camera values WITHOUT mutating ETS2's own FMOD system!
        // Our plugin's separate FMOD::Studio::System locks its own wnd_left/wnd_right/cabin_out to 1.0f,
        // while keeping ETS2's raw values intact preserves natural cabin acoustics for traffic, rain & tires
        // and prevents tin-can ambient leakage.
        void capture_value(const param_kind_t kind, const float raw_value)
        {
            if (kind == param_kind_t::other || !std::isfinite(raw_value)) return;

            const float clamped = std::clamp(raw_value, 0.0f, 1.0f);
            if (kind == param_kind_t::wnd_left)
            {
                g_wnd_left.store(clamped, std::memory_order_release);
            }
            else if (kind == param_kind_t::wnd_right)
            {
                g_wnd_right.store(clamped, std::memory_order_release);
            }
            else if (kind == param_kind_t::cabin_out)
            {
                g_cabin_out.store(clamped, std::memory_order_release);
            }
            g_active.store(true, std::memory_order_release);
            g_hit_count.fetch_add(1u, std::memory_order_relaxed);
        }

        inline bool is_game_system(void* system)
        {
            if (system == nullptr) return false;
            return system != g_plugin_system.load(std::memory_order_acquire);
        }

        // ---- C API Hooks ----
        FMOD_RESULT F_API hook_c_set_by_name(void* system, const char* name, float value, FMOD_BOOL ignoreseekspeed)
        {
            depth_guard_t guard;
            if (guard.is_outermost() && is_game_system(system))
            {
                capture_value(classify_name(name), value);
            }
            return g_orig_c_set_by_name(system, name, value, ignoreseekspeed);
        }

        FMOD_RESULT F_API hook_c_set_by_id(void* system, FMOD_STUDIO_PARAMETER_ID id, float value, FMOD_BOOL ignoreseekspeed)
        {
            depth_guard_t guard;
            if (guard.is_outermost() && is_game_system(system))
            {
                capture_value(classify_id(system, id), value);
            }
            return g_orig_c_set_by_id(system, id, value, ignoreseekspeed);
        }

        FMOD_RESULT F_API hook_c_set_by_ids(void* system,
                                            const FMOD_STUDIO_PARAMETER_ID* ids,
                                            float* values,
                                            int count,
                                            FMOD_BOOL ignoreseekspeed)
        {
            depth_guard_t guard;
            if (guard.is_outermost() && is_game_system(system) && ids != nullptr && values != nullptr && count > 0 && count <= 128)
            {
                for (int i = 0; i < count; ++i)
                {
                    capture_value(classify_id(system, ids[i]), values[i]);
                }
            }
            return g_orig_c_set_by_ids(system, ids, values, count, ignoreseekspeed);
        }

        FMOD_RESULT F_API hook_c_sys_update(void* system)
        {
            depth_guard_t guard;
            if (guard.is_outermost() && is_game_system(system))
            {
                sync_game_buses_on_update(system);
            }
            return g_orig_c_sys_update(system);
        }

        // ---- C++ MSVC x64 API Hooks ----
        FMOD_RESULT F_API hook_cpp_set_by_name(void* self, const char* name, float value, bool ignoreseekspeed)
        {
            depth_guard_t guard;
            if (guard.is_outermost() && is_game_system(self))
            {
                capture_value(classify_name(name), value);
            }
            return g_orig_cpp_set_by_name(self, name, value, ignoreseekspeed);
        }

        FMOD_RESULT F_API hook_cpp_set_by_id(void* self, FMOD_STUDIO_PARAMETER_ID id, float value, bool ignoreseekspeed)
        {
            depth_guard_t guard;
            if (guard.is_outermost() && is_game_system(self))
            {
                capture_value(classify_id(self, id), value);
            }
            return g_orig_cpp_set_by_id(self, id, value, ignoreseekspeed);
        }

        FMOD_RESULT F_API hook_cpp_set_by_ids(void* self,
                                              const FMOD_STUDIO_PARAMETER_ID* ids,
                                              float* values,
                                              int count,
                                              bool ignoreseekspeed)
        {
            depth_guard_t guard;
            if (guard.is_outermost() && is_game_system(self) && ids != nullptr && values != nullptr && count > 0 && count <= 128)
            {
                for (int i = 0; i < count; ++i)
                {
                    capture_value(classify_id(self, ids[i]), values[i]);
                }
            }
            return g_orig_cpp_set_by_ids(self, ids, values, count, ignoreseekspeed);
        }

        FMOD_RESULT F_API hook_cpp_sys_update(void* self)
        {
            depth_guard_t guard;
            if (guard.is_outermost() && is_game_system(self))
            {
                sync_game_buses_on_update(self);
            }
            return g_orig_cpp_sys_update(self);
        }
    } // namespace

    void set_plugin_system(void* plugin_fmod_system)
    {
        g_plugin_system.store(plugin_fmod_system, std::memory_order_release);
    }

    void set_override_game_params(const bool override_to_open)
    {
        (void)override_to_open;
    }

    void set_stock_mute_mask(const uint32_t mask)
    {
        g_desired_stock_mute_mask.store(mask, std::memory_order_release);
    }

    bool install(const scs_log_t scs_log)
    {
        g_log = scs_log;
        if (g_installed.load(std::memory_order_acquire))
        {
            return true;
        }

        HMODULE hMod = GetModuleHandleA("fmodstudio.dll");
        if (hMod == nullptr)
        {
            hMod = GetModuleHandleA("fmodstudioL.dll");
        }
        if (hMod == nullptr)
        {
            if (g_log != nullptr)
            {
                g_log(SCS_LOG_TYPE_warning, "[TS-Sound-Studio] fmodstudio.dll not found — FMOD Hook skipped");
            }
            return false;
        }

        g_fn_get_desc_by_id = reinterpret_cast<fn_get_desc_by_id_t>(
            GetProcAddress(hMod, "FMOD_Studio_System_GetParameterDescriptionByID"));
        g_fn_get_desc_by_name = reinterpret_cast<fn_get_desc_by_name_t>(
            GetProcAddress(hMod, "FMOD_Studio_System_GetParameterDescriptionByName"));
        g_fn_get_param_by_name = reinterpret_cast<fn_get_param_by_name_t>(
            GetProcAddress(hMod, "FMOD_Studio_System_GetParameterByName"));
        g_fn_get_bus_by_id = reinterpret_cast<fn_get_bus_by_id_t>(
            GetProcAddress(hMod, "FMOD_Studio_System_GetBusByID"));
        g_fn_get_bus = reinterpret_cast<fn_get_bus_t>(
            GetProcAddress(hMod, "FMOD_Studio_System_GetBus"));
        g_fn_bus_set_mute = reinterpret_cast<fn_bus_set_mute_t>(
            GetProcAddress(hMod, "FMOD_Studio_Bus_SetMute"));
        g_fn_bus_get_paused = reinterpret_cast<fn_bus_get_paused_t>(
            GetProcAddress(hMod, "FMOD_Studio_Bus_GetPaused"));

        const MH_STATUS init_st = MH_Initialize();
        if (init_st != MH_OK && init_st != MH_ERROR_ALREADY_INITIALIZED)
        {
            if (g_log != nullptr)
            {
                std::string msg = std::string("[TS-Sound-Studio] MinHook init failed: ") + MH_StatusToString(init_st);
                g_log(SCS_LOG_TYPE_warning, msg.c_str());
            }
            return false;
        }

        std::unordered_set<void*> hooked_addrs;
        int created = 0;

        auto try_hook = [&](const char* export_name, void* detour, void** orig_out) {
            void* target = reinterpret_cast<void*>(GetProcAddress(hMod, export_name));
            if (target == nullptr) return;
            if (hooked_addrs.count(target) > 0) return;
            const MH_STATUS st = MH_CreateHook(target, detour, orig_out);
            if (st == MH_OK)
            {
                hooked_addrs.insert(target);
                ++created;
            }
        };

        // Hook C API exports
        try_hook("FMOD_Studio_System_SetParameterByName",
                 reinterpret_cast<void*>(&hook_c_set_by_name),
                 reinterpret_cast<void**>(&g_orig_c_set_by_name));
        try_hook("FMOD_Studio_System_SetParameterByID",
                 reinterpret_cast<void*>(&hook_c_set_by_id),
                 reinterpret_cast<void**>(&g_orig_c_set_by_id));
        try_hook("FMOD_Studio_System_SetParametersByIDs",
                 reinterpret_cast<void*>(&hook_c_set_by_ids),
                 reinterpret_cast<void**>(&g_orig_c_set_by_ids));
        try_hook("FMOD_Studio_System_Update",
                 reinterpret_cast<void*>(&hook_c_sys_update),
                 reinterpret_cast<void**>(&g_orig_c_sys_update));

        // Hook C++ MSVC x64 API exports
        try_hook("?setParameterByName@System@Studio@FMOD@@QEAA?AW4FMOD_RESULT@@PEBDM_N@Z",
                 reinterpret_cast<void*>(&hook_cpp_set_by_name),
                 reinterpret_cast<void**>(&g_orig_cpp_set_by_name));
        try_hook("?setParameterByID@System@Studio@FMOD@@QEAA?AW4FMOD_RESULT@@UFMOD_STUDIO_PARAMETER_ID@@M_N@Z",
                 reinterpret_cast<void*>(&hook_cpp_set_by_id),
                 reinterpret_cast<void**>(&g_orig_cpp_set_by_id));
        try_hook("?setParametersByIDs@System@Studio@FMOD@@QEAA?AW4FMOD_RESULT@@PEBUFMOD_STUDIO_PARAMETER_ID@@PEAMH_N@Z",
                 reinterpret_cast<void*>(&hook_cpp_set_by_ids),
                 reinterpret_cast<void**>(&g_orig_cpp_set_by_ids));
        try_hook("?update@System@Studio@FMOD@@QEAA?AW4FMOD_RESULT@@XZ",
                 reinterpret_cast<void*>(&hook_cpp_sys_update),
                 reinterpret_cast<void**>(&g_orig_cpp_sys_update));

        if (created == 0)
        {
            MH_Uninitialize();
            if (g_log != nullptr)
            {
                g_log(SCS_LOG_TYPE_warning, "[TS-Sound-Studio] No fmodstudio.dll exports hooked");
            }
            return false;
        }

        const MH_STATUS en_st = MH_EnableHook(MH_ALL_HOOKS);
        if (en_st != MH_OK)
        {
            MH_Uninitialize();
            if (g_log != nullptr)
            {
                std::string msg = std::string("[TS-Sound-Studio] MinHook enable failed: ") + MH_StatusToString(en_st);
                g_log(SCS_LOG_TYPE_warning, msg.c_str());
            }
            return false;
        }

        g_installed.store(true, std::memory_order_release);
        if (g_log != nullptr)
        {
            std::string msg = "[TS-Sound-Studio] MinHook active on " + std::to_string(created) +
                              " fmodstudio.dll export(s) (direct stock bus replace + wnd/cabin tracking + pause sync!)";
            g_log(SCS_LOG_TYPE_message, msg.c_str());
        }
        return true;
    }

    void shutdown()
    {
        if (!g_installed.exchange(false, std::memory_order_acq_rel))
        {
            return;
        }
        g_desired_stock_mute_mask.store(0u, std::memory_order_release);
        {
            std::lock_guard<std::mutex> lock(g_bus_mutex);
            const uint32_t applied = g_applied_stock_mute_mask.exchange(0u, std::memory_order_acq_rel);
            if (applied != 0u && g_fn_bus_set_mute != nullptr)
            {
                for (auto& entry : g_stock_buses)
                {
                    if ((applied & entry.mask_bit) != 0u && entry.bus != nullptr)
                    {
                        g_fn_bus_set_mute(entry.bus, 0);
                    }
                }
            }
            g_stock_buses.clear();
            g_bus_cache_system = nullptr;
            g_bus_outside = nullptr;
            g_bus_outside_ext = nullptr;
        }
        MH_DisableHook(MH_ALL_HOOKS);
        MH_Uninitialize();
        g_plugin_system.store(nullptr, std::memory_order_release);
        g_active.store(false, std::memory_order_release);
        g_game_audio_paused.store(false, std::memory_order_release);
        g_last_game_system.store(nullptr, std::memory_order_release);
        std::lock_guard<std::mutex> lock(g_cache_mutex);
        g_id_cache.clear();
        g_id_wnd_left.store(0, std::memory_order_relaxed);
        g_id_wnd_right.store(0, std::memory_order_relaxed);
        g_id_cabin_out.store(0, std::memory_order_relaxed);
    }

    intercepted_state_t read_state()
    {
        intercepted_state_t st{};
        st.installed = g_installed.load(std::memory_order_acquire);
        st.active = g_active.load(std::memory_order_acquire);
        st.game_audio_paused = g_game_audio_paused.load(std::memory_order_acquire);
        st.wnd_left = g_wnd_left.load(std::memory_order_acquire);
        st.wnd_right = g_wnd_right.load(std::memory_order_acquire);
        st.cabin_out = g_cabin_out.load(std::memory_order_acquire);
        st.hit_count = g_hit_count.load(std::memory_order_relaxed);
        st.muted_stock_mask = g_applied_stock_mute_mask.load(std::memory_order_acquire);
        return st;
    }
} // namespace fmod_hook
