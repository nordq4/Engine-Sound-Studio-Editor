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

    // Hotkey edge tracking
    bool g_prev_mute_key = false;
    bool g_prev_dim_key = false;
    bool g_prev_win_toggle_key = false;
    bool g_prev_win_moving = false;
    bool g_prev_cam_keys[10] = {false};

    std::chrono::steady_clock::time_point g_last_frame_time{};
    bool g_has_frame_time = false;

    bool is_current_process_focused()
    {
        const HWND fg = GetForegroundWindow();
        if (fg == nullptr) return false;
        DWORD fg_pid = 0;
        GetWindowThreadProcessId(fg, &fg_pid);
        return fg_pid == GetCurrentProcessId();
    }

    bool is_key_pressed(const int vk)
    {
        if (vk <= 0) return false;
        return (GetAsyncKeyState(vk) & 0x8000) != 0;
    }

    bool is_modifier_held()
    {
        return is_key_pressed(VK_CONTROL) || is_key_pressed(VK_MENU) || is_key_pressed(VK_SHIFT);
    }

    bool should_engine_brake_sound_play()
    {
        return g_telemetry.engine_brake &&
               g_telemetry.effective_throttle < 0.05f &&
               g_telemetry.gear != 0 &&
               g_telemetry.effective_clutch < 0.05f;
    }

    void process_hotkeys_and_windows(const float dt)
    {
        if (g_fmod == nullptr || g_fmod->config == nullptr) return;

        // Global Mute hotkey (works even when unfocused or in-game)
        const int mute_vk = common::parse_virtual_key(g_fmod->config->mute_hotkey);
        const bool mute_down = is_key_pressed(mute_vk);
        if (mute_down && !g_prev_mute_key)
        {
            g_fmod->toggle_mute();
        }
        g_prev_mute_key = mute_down;

        // Quiet Mode (Dim) hotkey
        const int dim_vk = common::parse_virtual_key(g_fmod->config->dim_hotkey);
        const bool dim_down = is_key_pressed(dim_vk);
        if (dim_down && !g_prev_dim_key)
        {
            g_fmod->toggle_dim();
        }
        g_prev_dim_key = dim_down;

        // Camera & window tracking ONLY while game is actively focused and unpaused
        if (!is_current_process_focused() || g_fmod->is_game_paused()) return;

        const auto& dsp = g_fmod->config->dsp;

        // 1. MP-safe Camera View Tracking (supports top-row 0..9 AND Numpad 0..9):
        //    '1' = Interior Cabin (muffled unless window open)
        //    '2' = Chase Rear, '3' = Top, '4' = Roof, '5' = Lean-Out Left,
        //    '6' = Bumper Front, '7' = Wheel Side, '8' = Cinematic, '0' = Free, '9' = Next Camera Cycle
        if (dsp.camera_tracking && !is_modifier_held())
        {
            for (int digit = 0; digit <= 8; ++digit)
            {
                const bool down = is_key_pressed('0' + digit) || is_key_pressed(VK_NUMPAD0 + digit);
                if (down && !g_prev_cam_keys[digit])
                {
                    g_fmod->set_camera_mode(digit);
                }
                g_prev_cam_keys[digit] = down;
            }
            const bool next_cam_down = is_key_pressed('9') || is_key_pressed(VK_NUMPAD9);
            if (next_cam_down && !g_prev_cam_keys[9])
            {
                g_fmod->cycle_camera_mode();
            }
            g_prev_cam_keys[9] = next_cam_down;
        }

        // 2. Single-button Window Toggle key (instant smooth ~0.25s morph between closed cab & open window)
        const int w_tog = common::parse_virtual_key(dsp.window_toggle_key);
        const bool w_tog_down = is_key_pressed(w_tog);
        if (w_tog_down && !g_prev_win_toggle_key)
        {
            g_fmod->toggle_windows_open();
        }
        g_prev_win_toggle_key = w_tog_down;

        // 3. Window open/close hold keys (mirrors ETS2/ATS controls.sii automatically even if config is empty!)
        const int wl_open = common::parse_virtual_key(g_fmod->get_effective_window_key(0));
        const int wl_close = common::parse_virtual_key(g_fmod->get_effective_window_key(1));
        const int wr_open = common::parse_virtual_key(g_fmod->get_effective_window_key(2));
        const int wr_close = common::parse_virtual_key(g_fmod->get_effective_window_key(3));

        if (wl_open || wl_close || wr_open || wr_close)
        {
            float wl = g_fmod->get_window_left();
            float wr = g_fmod->get_window_right();
            constexpr float win_speed = 1.15f; // Snappy ~0.85s full travel matching ETS2/ATS window speed
            bool moving = false;

            if (is_key_pressed(wl_open)) { wl += win_speed * dt; moving = true; }
            if (is_key_pressed(wl_close)) { wl -= win_speed * dt; moving = true; }
            if (is_key_pressed(wr_open)) { wr += win_speed * dt; moving = true; }
            if (is_key_pressed(wr_close)) { wr -= win_speed * dt; moving = true; }

            if (moving)
            {
                g_fmod->set_window_positions(wl, wr);
                if (!g_prev_win_moving)
                {
                    g_fmod->set_global_parameter("window_stop", 0.0f);
                    g_fmod->set_slot_state("window_move", true, true);
                }
            }
            else if (g_prev_win_moving)
            {
                g_fmod->set_global_parameter("window_stop", 1.0f);
                g_fmod->set_slot_state("window_move", false);
                g_fmod->set_slot_state("window_click", true, false);
            }
            g_prev_win_moving = moving;
        }
    }
}

SCSAPI_VOID telemetry_pause(const scs_event_t event, const void* const event_info, scs_context_t context)
{
    (void)event_info;
    (void)context;
    if (g_fmod != nullptr)
    {
        g_fmod->set_game_paused(event == SCS_TELEMETRY_EVENT_paused);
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

    // 1. Window focus, hotkeys & live head rotation (SCS heading is [0..1) CCW turns, pitch is [-0.25..+0.25] turns)
    g_fmod->set_window_focused(is_current_process_focused());
    process_hotkeys_and_windows(dt);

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
    g_scs_log(SCS_LOG_TYPE_message, "[TS-Sound-Studio] Plugin loaded successfully!");
    return SCS_RESULT_ok;
}

SCSAPI_VOID scs_telemetry_shutdown(void)
{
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
