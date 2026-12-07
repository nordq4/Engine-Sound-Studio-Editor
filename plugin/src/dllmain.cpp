// dllmain.cpp : Pure Official SCS Telemetry SDK entry point for TS-Sound-Studio
// Fork of ts-fmod-plugin (MIT License, Copyright (c) 2020 dariowouters)
// Multiplayer-safe: NO memory reading/writing, NO signature scanning, NO DirectX/overlay hooks.

#include "pch.h"
#include "sdk_stores.h"
#include "telemetry_data.h"

namespace
{
    fmod_manager* g_fmod = nullptr;
    telemetry_data_t g_telemetry{};
    scs_log_t g_scs_log = nullptr;

    scs_telemetry_register_for_channel_t g_register_channel = nullptr;

    // Synthesized/edge-tracked telemetry states (100% derived from official SCS SDK channels)
    bool g_was_engine_running = false;
    bool g_was_electric_on = false;
    bool g_was_indicator_light_on = false;
    uint8_t g_indicator_stick_state = 0;
    bool g_was_park_brake_on = false;
    uint32_t g_prev_retarder_level = 0;
    bool g_is_retarder_playing = false;
    bool g_is_reverse_playing = false;
    int32_t g_prev_gear = 0;
    bool g_air_pressure_dropped = false;
    bool g_prev_high_beam = false;
    bool g_prev_low_beam = false;
    bool g_prev_parking_light = false;
    bool g_prev_wipers = false;
    bool g_prev_hazard = false;
    bool g_is_air_warning_playing = false;
    bool g_was_braking = false;
    float g_turbo_pressure = 0.0f;

    // Dedicated 60 Hz WinAPI Global Key Listener thread state (100% MP-safe, zero memory hooks)
    std::atomic<bool> g_input_running{false};
    std::atomic<bool> g_game_paused_atomic{false};
    std::atomic<bool> g_game_focused_atomic{true};
    std::thread g_input_thread;

    struct polled_input_state_t
    {
        bool toggle_mute_pending = false;
        bool toggle_dim_pending = false;
        bool cam_pending = false;
        int pending_cam_mode = 1;
        bool cam_cycle_pending = false;
        bool win_dirty = false;
        float wnd_left = 0.0f;
        float wnd_right = 0.0f;
        bool win_moving = false;
        bool direct_activity = false;
        bool has_toggle_target = false;
        float toggle_target = 0.0f;
    };
    std::mutex g_input_mutex;
    polled_input_state_t g_input_state{};
    bool g_prev_win_moving_sfx = false;

    std::chrono::steady_clock::time_point g_last_frame_time{};
    bool g_has_frame_time = false;

    bool is_game_window_focused()
    {
        const HWND fg = GetForegroundWindow();
        if (fg == nullptr) return false;
        DWORD fg_pid = 0;
        GetWindowThreadProcessId(fg, &fg_pid);
        if (fg_pid == 0) return false;
        if (fg_pid == GetCurrentProcessId()) return true;

        HANDLE hproc = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, fg_pid);
        if (hproc == nullptr) return false;
        char buf[MAX_PATH] = {0};
        DWORD sz = MAX_PATH;
        bool match = false;
        if (QueryFullProcessImageNameA(hproc, 0, buf, &sz) && sz > 0)
        {
            std::string full(buf, sz);
            const auto slash = full.find_last_of("\\/");
            const std::string exe = common::to_lower(slash != std::string::npos ? full.substr(slash + 1) : full);
            match = (exe == "eurotrucks2.exe" || exe == "amtrucks.exe");
        }
        CloseHandle(hproc);
        return match;
    }

    bool is_key_pressed(const int vk)
    {
        if (vk <= 0) return false;
        return (GetAsyncKeyState(vk) & 0x8000) != 0;
    }

    bool should_engine_brake_sound_play()
    {
        return g_telemetry.engine_brake &&
               g_telemetry.effective_throttle < 0.05f &&
               g_telemetry.gear != 0 &&
               g_telemetry.effective_clutch < 0.05f;
    }

    void input_listener_thread_func()
    {
        bool prev_mute = false;
        bool prev_dim = false;
        bool prev_win_toggle = false;
        bool prev_cam[10] = {false};

        auto last_t = std::chrono::steady_clock::now();

        while (g_input_running.load(std::memory_order_relaxed))
        {
            const auto now = std::chrono::steady_clock::now();
            float dt = std::chrono::duration<float>(now - last_t).count();
            last_t = now;
            dt = std::clamp(dt, 0.001f, 0.1f);

            const bool focused = is_game_window_focused();
            g_game_focused_atomic.store(focused, std::memory_order_relaxed);

            if (g_fmod != nullptr)
            {
                const auto snap = g_fmod->get_input_bindings_snapshot();

                // 1. Global Mute & Quiet Mode hotkeys (work regardless of focus)
                const bool mute_down = is_key_pressed(snap.mute_vk);
                const bool mute_edge = (mute_down && !prev_mute);
                prev_mute = mute_down;

                const bool dim_down = is_key_pressed(snap.dim_vk);
                const bool dim_edge = (dim_down && !prev_dim);
                prev_dim = dim_down;

                bool cam_edge = false;
                int cam_target = 1;
                bool cam_cycle_edge = false;
                bool win_toggle_edge = false;
                bool l_open = false, l_close = false, r_open = false, r_close = false;

                // 2. Camera & window keys ONLY while ETS2/ATS is actively focused and unpaused
                // Only ignore Alt (VK_MENU) so Alt+Tab never fires keys, while Shift/Ctrl driving never blocks!
                const bool allow_game_keys = focused && !g_game_paused_atomic.load(std::memory_order_relaxed) &&
                                             !is_key_pressed(VK_MENU);

                if (allow_game_keys)
                {
                    if (snap.camera_tracking)
                    {
                        for (int digit = 0; digit <= 8; ++digit)
                        {
                            const bool down =
                                (snap.cam_vks[digit] > 0 && is_key_pressed(snap.cam_vks[digit])) ||
                                is_key_pressed('0' + digit) ||
                                is_key_pressed(VK_NUMPAD0 + digit);
                            if (down && !prev_cam[digit])
                            {
                                cam_edge = true;
                                cam_target = digit;
                            }
                            prev_cam[digit] = down;
                        }
                        const bool next_down =
                            (snap.cam_vks[9] > 0 && is_key_pressed(snap.cam_vks[9])) ||
                            is_key_pressed('9') ||
                            is_key_pressed(VK_NUMPAD9);
                        if (next_down && !prev_cam[9])
                        {
                            cam_cycle_edge = true;
                        }
                        prev_cam[9] = next_down;
                    }
                    else
                    {
                        for (int i = 0; i < 10; ++i) prev_cam[i] = false;
                    }

                    const bool tog_down = is_key_pressed(snap.win_toggle_vk);
                    win_toggle_edge = (tog_down && !prev_win_toggle);
                    prev_win_toggle = tog_down;

                    l_open = is_key_pressed(snap.win_l_open_vk);
                    l_close = is_key_pressed(snap.win_l_close_vk);
                    r_open = is_key_pressed(snap.win_r_open_vk);
                    r_close = is_key_pressed(snap.win_r_close_vk);
                }
                else
                {
                    prev_win_toggle = false;
                    for (int i = 0; i < 10; ++i) prev_cam[i] = false;
                }

                {
                    std::lock_guard<std::mutex> lk(g_input_mutex);

                    if (mute_edge) g_input_state.toggle_mute_pending = true;
                    if (dim_edge) g_input_state.toggle_dim_pending = true;

                    if (cam_edge)
                    {
                        g_input_state.cam_pending = true;
                        g_input_state.pending_cam_mode = cam_target;
                        g_input_state.direct_activity = true;
                    }
                    if (cam_cycle_edge)
                    {
                        g_input_state.cam_cycle_pending = true;
                        g_input_state.direct_activity = true;
                    }

                    if (win_toggle_edge)
                    {
                        const float cur_open = std::max(g_input_state.wnd_left, g_input_state.wnd_right);
                        g_input_state.toggle_target = (cur_open >= 0.5f) ? 0.0f : 1.0f;
                        g_input_state.has_toggle_target = true;
                        g_input_state.direct_activity = true;
                    }

                    // Smooth real-ETS2 window roll (~1.67s full travel when holding, ~1.33s on toggle glide)
                    constexpr float hold_speed = 0.60f;
                    constexpr float toggle_speed = 0.75f;
                    const float prev_l = g_input_state.wnd_left;
                    const float prev_r = g_input_state.wnd_right;
                    const bool holding = (l_open || l_close || r_open || r_close);

                    if (holding)
                    {
                        g_input_state.has_toggle_target = false;
                        if (l_open) g_input_state.wnd_left = std::min(1.0f, g_input_state.wnd_left + hold_speed * dt);
                        if (l_close) g_input_state.wnd_left = std::max(0.0f, g_input_state.wnd_left - hold_speed * dt);
                        if (r_open) g_input_state.wnd_right = std::min(1.0f, g_input_state.wnd_right + hold_speed * dt);
                        if (r_close) g_input_state.wnd_right = std::max(0.0f, g_input_state.wnd_right - hold_speed * dt);
                    }
                    else if (g_input_state.has_toggle_target)
                    {
                        const float tgt = g_input_state.toggle_target;
                        const float step = toggle_speed * dt;
                        auto approach = [&](float& val) {
                            if (val < tgt) val = std::min(tgt, val + step);
                            else if (val > tgt) val = std::max(tgt, val - step);
                        };
                        approach(g_input_state.wnd_left);
                        approach(g_input_state.wnd_right);
                        if (std::fabs(g_input_state.wnd_left - tgt) < 0.001f &&
                            std::fabs(g_input_state.wnd_right - tgt) < 0.001f)
                        {
                            g_input_state.wnd_left = tgt;
                            g_input_state.wnd_right = tgt;
                            g_input_state.has_toggle_target = false;
                        }
                    }

                    const bool moved = (std::fabs(g_input_state.wnd_left - prev_l) > 0.0002f ||
                                        std::fabs(g_input_state.wnd_right - prev_r) > 0.0002f);
                    g_input_state.win_moving = holding || g_input_state.has_toggle_target;
                    if (moved)
                    {
                        g_input_state.win_dirty = true;
                        g_input_state.direct_activity = true;
                    }
                }
            }

            std::this_thread::sleep_for(std::chrono::milliseconds(16));
        }
    }

    void apply_polled_input()
    {
        if (g_fmod == nullptr) return;

        bool do_mute = false;
        bool do_dim = false;
        bool do_cam = false;
        int cam_mode = 1;
        bool do_cam_cycle = false;
        bool win_dirty = false;
        float wl = 0.0f;
        float wr = 0.0f;
        bool win_moving = false;
        bool direct_act = false;

        {
            std::lock_guard<std::mutex> lk(g_input_mutex);
            do_mute = g_input_state.toggle_mute_pending;
            do_dim = g_input_state.toggle_dim_pending;
            do_cam = g_input_state.cam_pending;
            cam_mode = g_input_state.pending_cam_mode;
            do_cam_cycle = g_input_state.cam_cycle_pending;
            win_dirty = g_input_state.win_dirty;
            wl = g_input_state.wnd_left;
            wr = g_input_state.wnd_right;
            win_moving = g_input_state.win_moving;
            direct_act = g_input_state.direct_activity;

            g_input_state.toggle_mute_pending = false;
            g_input_state.toggle_dim_pending = false;
            g_input_state.cam_pending = false;
            g_input_state.cam_cycle_pending = false;
            g_input_state.win_dirty = false;
            g_input_state.direct_activity = false;

            // Keep input thread window cache synced if fallback live_input.json changed it while idle
            if (!win_dirty && !win_moving)
            {
                g_input_state.wnd_left = g_fmod->get_window_left();
                g_input_state.wnd_right = g_fmod->get_window_right();
            }
        }

        if (direct_act) g_fmod->mark_direct_input_activity();
        if (do_mute) g_fmod->toggle_mute();
        if (do_dim) g_fmod->toggle_dim();
        if (do_cam) g_fmod->set_camera_mode(cam_mode);
        if (do_cam_cycle) g_fmod->cycle_camera_mode();

        if (win_dirty)
        {
            g_fmod->set_window_positions(wl, wr);
        }

        if (win_moving && !g_prev_win_moving_sfx)
        {
            g_fmod->set_global_parameter("window_stop", 0.0f);
            g_fmod->set_slot_state("window_move", true, true);
        }
        else if (!win_moving && g_prev_win_moving_sfx)
        {
            g_fmod->set_global_parameter("window_stop", 1.0f);
            g_fmod->set_slot_state("window_move", false);
            g_fmod->set_slot_state("window_click", true, false);
        }
        g_prev_win_moving_sfx = win_moving;
    }
}

SCSAPI_VOID telemetry_pause(const scs_event_t event, const void* const event_info, scs_context_t context)
{
    (void)event_info;
    (void)context;
    const bool paused = (event == SCS_TELEMETRY_EVENT_paused);
    g_game_paused_atomic.store(paused, std::memory_order_relaxed);
    if (g_fmod != nullptr)
    {
        g_fmod->set_game_paused(paused);
    }
}

SCSAPI_VOID telemetry_configuration(const scs_event_t event, const void* const event_info, scs_context_t context)
{
    (void)event;
    (void)context;
    if (event_info == nullptr) return;

    const auto* cfg = static_cast<const scs_telemetry_configuration_t*>(event_info);
    if (cfg->id == nullptr || cfg->attributes == nullptr) return;

    if (std::strcmp(cfg->id, SCS_TELEMETRY_CONFIG_truck) == 0)
    {
        std::string truck_id;
        std::string brand_id;
        std::string brand;
        std::string name;

        for (const scs_named_value_t* attr = cfg->attributes; attr->name != nullptr; ++attr)
        {
            if (std::strcmp(attr->name, SCS_TELEMETRY_CONFIG_ATTRIBUTE_id) == 0 &&
                attr->value.type == SCS_VALUE_TYPE_string)
            {
                truck_id = attr->value.value_string.value;
            }
            else if (std::strcmp(attr->name, SCS_TELEMETRY_CONFIG_ATTRIBUTE_brand_id) == 0 &&
                     attr->value.type == SCS_VALUE_TYPE_string)
            {
                brand_id = attr->value.value_string.value;
            }
            else if (std::strcmp(attr->name, SCS_TELEMETRY_CONFIG_ATTRIBUTE_brand) == 0 &&
                     attr->value.type == SCS_VALUE_TYPE_string)
            {
                brand = attr->value.value_string.value;
            }
            else if (std::strcmp(attr->name, SCS_TELEMETRY_CONFIG_ATTRIBUTE_name) == 0 &&
                     attr->value.type == SCS_VALUE_TYPE_string)
            {
                name = attr->value.value_string.value;
            }
            else if (std::strcmp(attr->name, SCS_TELEMETRY_CONFIG_ATTRIBUTE_rpm_limit) == 0 &&
                     attr->value.type == SCS_VALUE_TYPE_float)
            {
                if (attr->value.value_float.value > 500.0f)
                {
                    g_telemetry.rpm_limit = attr->value.value_float.value;
                }
            }
            else if (std::strcmp(attr->name, SCS_TELEMETRY_CONFIG_ATTRIBUTE_retarder_step_count) == 0 &&
                     attr->value.type == SCS_VALUE_TYPE_u32)
            {
                g_telemetry.retarder_steps = attr->value.value_u32.value;
            }
        }

        g_telemetry.truck_id = truck_id;
        g_telemetry.truck_brand_id = brand_id;
        g_telemetry.truck_brand = brand;
        g_telemetry.truck_name = name;

        if (g_fmod != nullptr && !truck_id.empty())
        {
            g_fmod->on_truck_changed(truck_id, brand_id, brand, name);
        }
    }
}

SCSAPI_VOID telemetry_tick(const scs_event_t event, const void* const event_info, scs_context_t context)
{
    (void)event;
    (void)event_info;
    (void)context;
    if (g_fmod == nullptr) return;

    const auto now = std::chrono::steady_clock::now();
    float dt = 0.016f;
    if (g_has_frame_time)
    {
        dt = std::chrono::duration<float>(now - g_last_frame_time).count();
        dt = std::clamp(dt, 0.001f, 0.1f);
    }
    g_last_frame_time = now;
    g_has_frame_time = true;

    // 1. Window focus, 60 Hz polled hotkeys/windows/cameras & live head rotation
    g_fmod->set_window_focused(g_game_focused_atomic.load(std::memory_order_relaxed));
    apply_polled_input();

    float h_turns = g_telemetry.head_offset.orientation.heading;
    if (h_turns > 0.5f) h_turns -= 1.0f;
    else if (h_turns < -0.5f) h_turns += 1.0f;
    const float yaw_rad = h_turns * 6.2831853f;
    const float pitch_rad = std::clamp(g_telemetry.head_offset.orientation.pitch, -0.25f, 0.25f) * 6.2831853f;
    g_fmod->set_head_rotation(yaw_rad, pitch_rad);

    // 2. Engine, Exhaust & Turbo (strictly from official SCS Telemetry channels)
    const bool engine_running = g_telemetry.engine_enabled || (g_telemetry.rpm > 50.0f);

    g_fmod->set_slot_parameter("engine", "rpm", g_telemetry.rpm);
    g_fmod->set_slot_parameter("exhaust", "rpm", g_telemetry.rpm);
    g_fmod->set_slot_parameter("engine", "load", g_telemetry.effective_throttle);
    g_fmod->set_slot_parameter("exhaust", "load", g_telemetry.effective_throttle);

    // Synthesize smooth turbo spool pressure [0..1] from RPM & throttle load
    const float norm_rpm = std::clamp(g_telemetry.rpm / std::max(g_telemetry.rpm_limit, 1800.0f), 0.0f, 1.0f);
    const float target_turbo = engine_running
                                   ? std::clamp(norm_rpm * (0.25f + 0.75f * g_telemetry.effective_throttle), 0.0f, 1.0f)
                                   : 0.0f;
    const float spool_rate = (target_turbo > g_turbo_pressure) ? 3.5f : 2.2f;
    g_turbo_pressure += (target_turbo - g_turbo_pressure) * std::clamp(dt * spool_rate, 0.0f, 1.0f);
    g_fmod->set_slot_parameter("turbo", "turbo", g_turbo_pressure);
    g_fmod->update_telemetry_cache(g_telemetry.rpm, g_telemetry.effective_throttle, g_turbo_pressure);

    // Engine start/stop transitions
    if (engine_running && !g_was_engine_running)
    {
        g_fmod->set_slot_parameter("engine", "play", 1.0f);
        g_fmod->set_slot_parameter("exhaust", "play", 1.0f);
        g_fmod->set_slot_parameter("turbo", "play", 1.0f);
        g_fmod->set_slot_state("engine", true);
        g_fmod->set_slot_state("exhaust", true);
        g_fmod->set_slot_state("turbo", true);
    }
    else if (!engine_running && g_was_engine_running)
    {
        g_fmod->set_slot_parameter("engine", "play", 0.0f);
        g_fmod->set_slot_parameter("exhaust", "play", 0.0f);
        g_fmod->set_slot_parameter("turbo", "play", 0.0f);
    }
    g_was_engine_running = engine_running;

    // Electric ignition key clicks
    if (g_telemetry.electric_enabled != g_was_electric_on)
    {
        g_fmod->set_slot_state(g_telemetry.electric_enabled ? "keys_start" : "keys_stop", true);
        g_was_electric_on = g_telemetry.electric_enabled;
    }

    // Engine brake parameter
    g_fmod->set_slot_parameter("engine", "brake", should_engine_brake_sound_play() ? 1.0f : 0.0f);

    // 3. Brakes, Air Gear, Retarder & Pneumatics
    if (g_telemetry.park_brake_on != g_was_park_brake_on)
    {
        g_fmod->set_slot_state(g_was_park_brake_on ? "park_brake_off" : "park_brake", true);
        g_was_park_brake_on = g_telemetry.park_brake_on;
    }

    const bool braking_now = g_telemetry.effective_brake > 0.25f;
    if (!braking_now && g_was_braking)
    {
        g_fmod->set_slot_state("air_brake", true, true);
    }
    g_was_braking = braking_now;

    // Air compressor dryer cutoff sneeze after recharging pressure
    if (g_telemetry.brake_air_pressure > 1.0f && g_telemetry.brake_air_pressure < 105.0f)
    {
        g_air_pressure_dropped = true;
    }
    else if (g_air_pressure_dropped && g_telemetry.brake_air_pressure >= 115.0f)
    {
        g_air_pressure_dropped = false;
        g_fmod->set_slot_state("air_cutoff", true, true);
    }

    // Pneumatic gear shift air sound (Max2712 / Kriechbaum effects/air_gear)
    if (g_telemetry.gear != g_prev_gear)
    {
        if (engine_running && g_telemetry.gear != 0)
        {
            g_fmod->set_slot_state("air_gear", true, true);
        }
        g_prev_gear = g_telemetry.gear;
    }

    // Reverse alarm beep
    const bool reverse_now = (g_telemetry.gear < 0) && engine_running;
    if (reverse_now && !g_is_reverse_playing)
    {
        g_is_reverse_playing = true;
        g_fmod->set_slot_state("reverse", true, true);
    }
    else if (!reverse_now && g_is_reverse_playing)
    {
        g_is_reverse_playing = false;
        g_fmod->set_slot_state("reverse", false);
    }

    // Retarder stalk click + continuous retarder sound (Max2712 retarder/retarder)
    if (g_telemetry.retarder_level != g_prev_retarder_level)
    {
        g_fmod->set_slot_state("stick_retarder", true);
        g_prev_retarder_level = g_telemetry.retarder_level;
    }
    const bool retarder_active = (g_telemetry.retarder_level > 0) && (std::fabs(g_telemetry.speed) > 1.0f);
    if (retarder_active)
    {
        const float steps = static_cast<float>(std::max<uint32_t>(g_telemetry.retarder_steps, 1u));
        const float ret_norm = std::clamp(static_cast<float>(g_telemetry.retarder_level) / steps, 0.0f, 1.0f);
        g_fmod->set_slot_parameter("retarder", "retarder", ret_norm);
        g_fmod->set_global_parameter("retarder", ret_norm);
        if (!g_is_retarder_playing)
        {
            g_is_retarder_playing = true;
            g_fmod->set_slot_state("retarder", true, true);
        }
    }
    else if (g_is_retarder_playing)
    {
        g_is_retarder_playing = false;
        g_fmod->set_slot_parameter("retarder", "retarder", 0.0f);
        g_fmod->set_global_parameter("retarder", 0.0f);
        g_fmod->set_slot_state("retarder", false);
    }

    // 4. Warnings
    const bool air_warn_active =
        (g_telemetry.brake_air_pressure_warning || g_telemetry.brake_air_pressure_emergency) &&
        g_telemetry.engine_enabled;
    if (air_warn_active)
    {
        g_is_air_warning_playing = true;
        g_fmod->set_slot_state("air_warning", true, true);
    }
    else if (g_is_air_warning_playing)
    {
        g_is_air_warning_playing = false;
        g_fmod->set_slot_state("air_warning", false);
    }

    // 5. Interior & Cabin Controls
    if ((g_telemetry.light_lblinker || g_telemetry.light_rblinker) && !g_was_indicator_light_on)
    {
        g_fmod->set_slot_state("blinker_on", true);
        g_was_indicator_light_on = true;
    }
    else if (!g_telemetry.light_lblinker && !g_telemetry.light_rblinker && g_was_indicator_light_on)
    {
        g_fmod->set_slot_state("blinker_off", true);
        g_was_indicator_light_on = false;
    }

    const bool hazard_now = g_telemetry.lblinker && g_telemetry.rblinker;
    if (hazard_now != g_prev_hazard)
    {
        g_fmod->set_slot_state("stick_hazard_warning", true);
        g_prev_hazard = hazard_now;
    }

    const uint8_t current_blinker_stick = hazard_now ? 0 : (g_telemetry.lblinker ? 1 : (g_telemetry.rblinker ? 2 : 0));
    if (current_blinker_stick != g_indicator_stick_state && current_blinker_stick != 0)
    {
        g_fmod->set_slot_state("stick_blinker", true);
        g_indicator_stick_state = current_blinker_stick;
    }
    else if (current_blinker_stick == 0 && g_indicator_stick_state != 0)
    {
        g_fmod->set_slot_state("stick_blinker_off", true);
        g_indicator_stick_state = 0;
    }

    if (g_telemetry.high_beam != g_prev_high_beam)
    {
        g_fmod->set_slot_state("stick_high_beam", true);
        g_prev_high_beam = g_telemetry.high_beam;
    }

    if (g_telemetry.light_low_beam != g_prev_low_beam || g_telemetry.light_parking != g_prev_parking_light)
    {
        g_fmod->set_slot_state("stick_lights", true);
        g_prev_low_beam = g_telemetry.light_low_beam;
        g_prev_parking_light = g_telemetry.light_parking;
    }

    if (g_telemetry.wipers != g_prev_wipers)
    {
        g_fmod->set_slot_state("stick_wipers", true);
        if (g_telemetry.wipers)
        {
            g_fmod->set_slot_state("wipers_up", true, true);
        }
        g_prev_wipers = g_telemetry.wipers;
    }

    // 6. Tick FMOD (fades, single-path cabin acoustics morph, mute/dim, fast 150ms hot-reload, status heartbeat)
    g_fmod->tick(dt, engine_running);
}

#define REGISTER_CH(name, index, type, field) \
    g_register_channel(SCS_TELEMETRY_##name, index, SCS_VALUE_TYPE_##type, \
                       SCS_TELEMETRY_CHANNEL_FLAG_no_value, telemetry_store_##type, &g_telemetry.field)

static void register_telemetry_channels()
{
    REGISTER_CH(TRUCK_CHANNEL_electric_enabled, SCS_U32_NIL, bool, electric_enabled);
    REGISTER_CH(TRUCK_CHANNEL_engine_enabled, SCS_U32_NIL, bool, engine_enabled);
    REGISTER_CH(TRUCK_CHANNEL_engine_rpm, SCS_U32_NIL, float, rpm);
    REGISTER_CH(TRUCK_CHANNEL_engine_gear, SCS_U32_NIL, s32, gear);
    REGISTER_CH(TRUCK_CHANNEL_speed, SCS_U32_NIL, float, speed);

    REGISTER_CH(TRUCK_CHANNEL_effective_throttle, SCS_U32_NIL, float, effective_throttle);
    REGISTER_CH(TRUCK_CHANNEL_effective_brake, SCS_U32_NIL, float, effective_brake);
    REGISTER_CH(TRUCK_CHANNEL_effective_clutch, SCS_U32_NIL, float, effective_clutch);
    REGISTER_CH(TRUCK_CHANNEL_cruise_control, SCS_U32_NIL, float, cruise_control);

    REGISTER_CH(TRUCK_CHANNEL_motor_brake, SCS_U32_NIL, bool, engine_brake);
    REGISTER_CH(TRUCK_CHANNEL_parking_brake, SCS_U32_NIL, bool, park_brake_on);
    REGISTER_CH(TRUCK_CHANNEL_retarder_level, SCS_U32_NIL, u32, retarder_level);
    REGISTER_CH(TRUCK_CHANNEL_brake_air_pressure, SCS_U32_NIL, float, brake_air_pressure);
    REGISTER_CH(TRUCK_CHANNEL_brake_air_pressure_warning, SCS_U32_NIL, bool, brake_air_pressure_warning);
    REGISTER_CH(TRUCK_CHANNEL_brake_air_pressure_emergency, SCS_U32_NIL, bool, brake_air_pressure_emergency);

    REGISTER_CH(TRUCK_CHANNEL_lblinker, SCS_U32_NIL, bool, lblinker);
    REGISTER_CH(TRUCK_CHANNEL_rblinker, SCS_U32_NIL, bool, rblinker);
    REGISTER_CH(TRUCK_CHANNEL_light_lblinker, SCS_U32_NIL, bool, light_lblinker);
    REGISTER_CH(TRUCK_CHANNEL_light_rblinker, SCS_U32_NIL, bool, light_rblinker);
    REGISTER_CH(TRUCK_CHANNEL_light_parking, SCS_U32_NIL, bool, light_parking);
    REGISTER_CH(TRUCK_CHANNEL_light_low_beam, SCS_U32_NIL, bool, light_low_beam);
    REGISTER_CH(TRUCK_CHANNEL_light_high_beam, SCS_U32_NIL, bool, high_beam);
    REGISTER_CH(TRUCK_CHANNEL_light_beacon, SCS_U32_NIL, bool, light_beacon);
    REGISTER_CH(TRUCK_CHANNEL_wipers, SCS_U32_NIL, bool, wipers);

    REGISTER_CH(TRUCK_CHANNEL_fuel_warning, SCS_U32_NIL, bool, fuel_warning);
    REGISTER_CH(TRUCK_CHANNEL_oil_pressure_warning, SCS_U32_NIL, bool, oil_pressure_warning);
    REGISTER_CH(TRUCK_CHANNEL_water_temperature_warning, SCS_U32_NIL, bool, water_temperature_warning);
    REGISTER_CH(TRUCK_CHANNEL_battery_voltage_warning, SCS_U32_NIL, bool, battery_voltage_warning);

    REGISTER_CH(TRUCK_CHANNEL_navigation_speed_limit, SCS_U32_NIL, float, navigation_speed_limit);
    REGISTER_CH(TRUCK_CHANNEL_head_offset, SCS_U32_NIL, fplacement, head_offset);
}

#undef REGISTER_CH

SCSAPI_RESULT scs_telemetry_init(const scs_u32_t version, const scs_telemetry_init_params_t* const params)
{
    if (version != SCS_TELEMETRY_VERSION_1_00 && version != SCS_TELEMETRY_VERSION_1_01)
    {
        return SCS_RESULT_unsupported;
    }

    const auto* const version_params = static_cast<const scs_telemetry_init_params_v101_t*>(params);
    g_scs_log = version_params->common.log;

    const std::string game_id = (version_params->common.game_id != nullptr)
                                    ? std::string(version_params->common.game_id)
                                    : std::string("eut2");

    std::stringstream ss;
    ss << "[TS-Sound-Studio v" << common::plugin_version << "] Initializing pure SCS Telemetry SDK plugin for game '"
       << game_id << "' (MP-safe mode, no memory hooks)";
    g_scs_log(SCS_LOG_TYPE_message, ss.str().c_str());

    const bool events_ok =
        (version_params->register_for_event(SCS_TELEMETRY_EVENT_configuration, telemetry_configuration, nullptr) == SCS_RESULT_ok) &&
        (version_params->register_for_event(SCS_TELEMETRY_EVENT_paused, telemetry_pause, nullptr) == SCS_RESULT_ok) &&
        (version_params->register_for_event(SCS_TELEMETRY_EVENT_started, telemetry_pause, nullptr) == SCS_RESULT_ok) &&
        (version_params->register_for_event(SCS_TELEMETRY_EVENT_frame_end, telemetry_tick, nullptr) == SCS_RESULT_ok);

    if (!events_ok)
    {
        g_scs_log(SCS_LOG_TYPE_error, "[TS-Sound-Studio] Failed to register SCS telemetry event callbacks");
        return SCS_RESULT_generic_error;
    }

    g_register_channel = version_params->register_for_channel;

    g_fmod = new fmod_manager(g_scs_log, game_id);
    if (!g_fmod->init())
    {
        g_scs_log(SCS_LOG_TYPE_error, "[TS-Sound-Studio] Failed to initialize FMOD manager");
        delete g_fmod;
        g_fmod = nullptr;
        return SCS_RESULT_generic_error;
    }

    register_telemetry_channels();

    // Start dedicated 60 Hz WinAPI Global Key Listener thread (100% MP-safe)
    g_input_running.store(true, std::memory_order_relaxed);
    g_input_thread = std::thread(input_listener_thread_func);

    g_scs_log(SCS_LOG_TYPE_message, "[TS-Sound-Studio] Plugin loaded successfully!");
    return SCS_RESULT_ok;
}

SCSAPI_VOID scs_telemetry_shutdown(void)
{
    g_input_running.store(false, std::memory_order_relaxed);
    if (g_input_thread.joinable())
    {
        g_input_thread.join();
    }

    if (g_fmod != nullptr)
    {
        delete g_fmod;
        g_fmod = nullptr;
    }
    if (g_scs_log != nullptr)
    {
        g_scs_log(SCS_LOG_TYPE_message, "[TS-Sound-Studio] Plugin unloaded cleanly");
    }
}

BOOL APIENTRY DllMain(HMODULE hModule, DWORD ul_reason_for_call, LPVOID lpReserved)
{
    (void)lpReserved;
    if (ul_reason_for_call == DLL_PROCESS_ATTACH)
    {
        DisableThreadLibraryCalls(hModule);
    }
    return TRUE;
}
