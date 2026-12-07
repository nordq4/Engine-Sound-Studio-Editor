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

        using fn_cpp_set_by_name_t = FMOD_RESULT(F_API*)(void*, const char*, float, bool);
        using fn_cpp_set_by_id_t = FMOD_RESULT(F_API*)(void*, FMOD_STUDIO_PARAMETER_ID, float, bool);
        using fn_cpp_set_by_ids_t = FMOD_RESULT(F_API*)(void*, const FMOD_STUDIO_PARAMETER_ID*, float*, int, bool);

        // Read-only metadata/value query function pointers (never hooked)
        using fn_get_desc_by_id_t = FMOD_RESULT(F_API*)(void*, FMOD_STUDIO_PARAMETER_ID, FMOD_STUDIO_PARAMETER_DESCRIPTION*);
        using fn_get_desc_by_name_t = FMOD_RESULT(F_API*)(void*, const char*, FMOD_STUDIO_PARAMETER_DESCRIPTION*);
        using fn_get_param_by_name_t = FMOD_RESULT(F_API*)(void*, const char*, float*, float*);

        fn_c_set_by_name_t g_orig_c_set_by_name = nullptr;
        fn_c_set_by_id_t g_orig_c_set_by_id = nullptr;
        fn_c_set_by_ids_t g_orig_c_set_by_ids = nullptr;

        fn_cpp_set_by_name_t g_orig_cpp_set_by_name = nullptr;
        fn_cpp_set_by_id_t g_orig_cpp_set_by_id = nullptr;
        fn_cpp_set_by_ids_t g_orig_cpp_set_by_ids = nullptr;

        fn_get_desc_by_id_t g_fn_get_desc_by_id = nullptr;
        fn_get_desc_by_name_t g_fn_get_desc_by_name = nullptr;
        fn_get_param_by_name_t g_fn_get_param_by_name = nullptr;

        scs_log_t g_log = nullptr;
        std::atomic<bool> g_installed{false};
        std::atomic<void*> g_plugin_system{nullptr};
        std::atomic<bool> g_override_game_params{false};

        // Captured real values from ETS2/ATS FMOD Studio
        std::atomic<bool> g_active{false};
        std::atomic<float> g_wnd_left{0.0f};
        std::atomic<float> g_wnd_right{0.0f};
        std::atomic<float> g_cabin_out{0.0f};
        std::atomic<uint32_t> g_hit_count{0};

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
                // Read initial live value from the game's FMOD before any override occurs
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

            // Lock-free fast path (covers 99.9% of frames after initial warm-up)
            if (key == g_id_wnd_left.load(std::memory_order_acquire)) return param_kind_t::wnd_left;
            if (key == g_id_wnd_right.load(std::memory_order_acquire)) return param_kind_t::wnd_right;
            if (key == g_id_cabin_out.load(std::memory_order_acquire)) return param_kind_t::cabin_out;

            warm_game_system_ids(game_sys);

            // Re-check lock-free slots after warm-up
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

        // Record real game value and return value to pass into game's FMOD (1.0f if override active, else original).
        float intercept_value(const param_kind_t kind, const float raw_value)
        {
            if (kind == param_kind_t::other) return raw_value;
            if (!std::isfinite(raw_value)) return raw_value;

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

            // When our muffling is active, pass 1.0f into the game's FMOD to disable SCS's tin-can cabin filter
            return g_override_game_params.load(std::memory_order_relaxed) ? 1.0f : raw_value;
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
            float forward_val = value;
            if (guard.is_outermost() && is_game_system(system))
            {
                forward_val = intercept_value(classify_name(name), value);
            }
            return g_orig_c_set_by_name(system, name, forward_val, ignoreseekspeed);
        }

        FMOD_RESULT F_API hook_c_set_by_id(void* system, FMOD_STUDIO_PARAMETER_ID id, float value, FMOD_BOOL ignoreseekspeed)
        {
            depth_guard_t guard;
            float forward_val = value;
            if (guard.is_outermost() && is_game_system(system))
            {
                forward_val = intercept_value(classify_id(system, id), value);
            }
            return g_orig_c_set_by_id(system, id, forward_val, ignoreseekspeed);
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
                float patched[128];
                bool any_patched = false;
                for (int i = 0; i < count; ++i)
                {
                    const float orig_v = values[i];
                    const float fwd_v = intercept_value(classify_id(system, ids[i]), orig_v);
                    patched[i] = fwd_v;
                    if (fwd_v != orig_v) any_patched = true;
                }
                return g_orig_c_set_by_ids(system, ids, any_patched ? patched : values, count, ignoreseekspeed);
            }
            return g_orig_c_set_by_ids(system, ids, values, count, ignoreseekspeed);
        }

        // ---- C++ MSVC x64 API Hooks ----
        FMOD_RESULT F_API hook_cpp_set_by_name(void* self, const char* name, float value, bool ignoreseekspeed)
        {
            depth_guard_t guard;
            float forward_val = value;
            if (guard.is_outermost() && is_game_system(self))
            {
                forward_val = intercept_value(classify_name(name), value);
            }
            return g_orig_cpp_set_by_name(self, name, forward_val, ignoreseekspeed);
        }

        FMOD_RESULT F_API hook_cpp_set_by_id(void* self, FMOD_STUDIO_PARAMETER_ID id, float value, bool ignoreseekspeed)
        {
            depth_guard_t guard;
            float forward_val = value;
            if (guard.is_outermost() && is_game_system(self))
            {
                forward_val = intercept_value(classify_id(self, id), value);
            }
            return g_orig_cpp_set_by_id(self, id, forward_val, ignoreseekspeed);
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
                float patched[128];
                bool any_patched = false;
                for (int i = 0; i < count; ++i)
                {
                    const float orig_v = values[i];
                    const float fwd_v = intercept_value(classify_id(self, ids[i]), orig_v);
                    patched[i] = fwd_v;
                    if (fwd_v != orig_v) any_patched = true;
                }
                return g_orig_cpp_set_by_ids(self, ids, any_patched ? patched : values, count, ignoreseekspeed);
            }
            return g_orig_cpp_set_by_ids(self, ids, values, count, ignoreseekspeed);
        }
    } // namespace

    void set_plugin_system(void* plugin_fmod_system)
    {
        g_plugin_system.store(plugin_fmod_system, std::memory_order_release);
    }

    void set_override_game_params(const bool override_to_open)
    {
        g_override_game_params.store(override_to_open, std::memory_order_relaxed);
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

        // Hook C++ MSVC x64 API exports (in case eurotrucks2.exe calls FMOD::Studio::System methods directly)
        try_hook("?setParameterByName@System@Studio@FMOD@@QEAA?AW4FMOD_RESULT@@PEBDM_N@Z",
                 reinterpret_cast<void*>(&hook_cpp_set_by_name),
                 reinterpret_cast<void**>(&g_orig_cpp_set_by_name));
        try_hook("?setParameterByID@System@Studio@FMOD@@QEAA?AW4FMOD_RESULT@@UFMOD_STUDIO_PARAMETER_ID@@M_N@Z",
                 reinterpret_cast<void*>(&hook_cpp_set_by_id),
                 reinterpret_cast<void**>(&g_orig_cpp_set_by_id));
        try_hook("?setParametersByIDs@System@Studio@FMOD@@QEAA?AW4FMOD_RESULT@@PEBUFMOD_STUDIO_PARAMETER_ID@@PEAMH_N@Z",
                 reinterpret_cast<void*>(&hook_cpp_set_by_ids),
                 reinterpret_cast<void**>(&g_orig_cpp_set_by_ids));

        if (created == 0)
        {
            MH_Uninitialize();
            if (g_log != nullptr)
            {
                g_log(SCS_LOG_TYPE_warning, "[TS-Sound-Studio] No fmodstudio.dll parameter exports hooked");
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
                              " fmodstudio.dll parameter export(s) (patch-independent wnd_left/wnd_right/cabin_out tracking!)";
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
        MH_DisableHook(MH_ALL_HOOKS);
        MH_Uninitialize();
        g_plugin_system.store(nullptr, std::memory_order_release);
        g_active.store(false, std::memory_order_release);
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
        st.wnd_left = g_wnd_left.load(std::memory_order_acquire);
        st.wnd_right = g_wnd_right.load(std::memory_order_acquire);
        st.cabin_out = g_cabin_out.load(std::memory_order_acquire);
        st.hit_count = g_hit_count.load(std::memory_order_relaxed);
        return st;
    }
} // namespace fmod_hook
