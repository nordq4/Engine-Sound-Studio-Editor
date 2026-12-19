// dllmain.cpp : SCS Telemetry SDK + read-only sound_library_t acoustics entry point for TS-Sound-Studio
// Fork of ts-fmod-plugin (MIT License, Copyright (c) 2020 dariowouters)
// Zero window/camera keyboard hooks or controls.sii parsing: reads wnd_left, wnd_right & cabin_out directly from game memory.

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
    float g_prev_telem_rpm = 0.0f;
    uint32_t g_engine_phase = 0; // 0 = off, 1 = cranking (starter), 2 = running, 3 = shutting down
    float g_crank_idle_timer = 0.0f;
    float g_engine_run_time = 0.0f;
    float g_shutdown_timer = 0.0f;
    float g_post_stop_timer = 0.0f;
    bool g_engine_events_stopped = true;

    // SCS frame_start paused_simulation_time freeze detector (catches Escape/СТО/Map/Garage/Dealer even if EVENT_paused is missed)
    scs_timestamp_t g_prev_paused_sim_time = 0;
    bool g_has_prev_sim_time = false;
    int g_sim_freeze_frames = 0;

    // Read-only ETS2/ATS memory reader (sound_library_t fallback + game_actor_u engine_state/turbo_pressure)
    scs_game_memory g_game_memory;

    // Global Mute/Dim hotkey edge tracking only (window & camera states come directly from ETS2 FMOD Hook + memory + head_offset!)
    bool g_prev_mute_key = false;
    bool g_prev_dim_key = false;

    std::chrono::steady_clock::time_point g_last_frame_time{};
    bool g_has_frame_time = false;

    bool is_game_window_focused()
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

    bool should_engine_brake_sound_play()
    {
        return g_telemetry.engine_enabled &&
               g_telemetry.engine_brake &&
               g_telemetry.effective_throttle < 0.05f &&
               g_telemetry.gear != 0 &&
               g_telemetry.effective_clutch < 0.05f;
    }

    void process_global_hotkeys()
    {
        if (g_fmod == nullptr || g_fmod->config == nullptr) return;

        const int mute_vk = common::parse_virtual_key(g_fmod->config->mute_hotkey);
        const bool mute_down = is_key_pressed(mute_vk);
        if (mute_down && !g_prev_mute_key)
        {
            g_fmod->toggle_mute();
        }
        g_prev_mute_key = mute_down;

        const int dim_vk = common::parse_virtual_key(g_fmod->config->dim_hotkey);
        const bool dim_down = is_key_pressed(dim_vk);
        if (dim_down && !g_prev_dim_key)
        {
            g_fmod->toggle_dim();
        }
        g_prev_dim_key = dim_down;
    }
}

SCSAPI_VOID telemetry_pause(const scs_event_t event, const void* const event_info, scs_context_t context)
{
    (void)event_info;
    (void)context;
    if (g_fmod != nullptr)
    {
        const bool paused = (event == SCS_TELEMETRY_EVENT_paused);
        if (!paused)
        {
            g_sim_freeze_frames = 0;
        }
        g_fmod->set_game_paused(paused);
    }
}

SCSAPI_VOID telemetry_frame_start(const scs_event_t event, const void* const event_info, scs_context_t context)
{
    (void)event;
    (void)context;
    if (g_fmod == nullptr || event_info == nullptr) return;

    const auto* info = static_cast<const scs_telemetry_frame_start_t*>(event_info);
    if ((info->flags & SCS_TELEMETRY_FRAME_START_FLAG_timer_restart) != 0u)
    {
        g_has_prev_sim_time = false;
        g_sim_freeze_frames = 0;
    }

    if (g_has_prev_sim_time)
    {
        if (info->paused_simulation_time == g_prev_paused_sim_time)
        {
            if (g_sim_freeze_frames < 10) ++g_sim_freeze_frames;
            if (g_sim_freeze_frames >= 3)
            {
                g_fmod->set_sim_time_paused(true);
            }
        }
        else
        {
            g_sim_freeze_frames = 0;
            g_fmod->set_sim_time_paused(false);
        }
    }
    g_prev_paused_sim_time = info->paused_simulation_time;
    g_has_prev_sim_time = true;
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
            else if (std::strcmp(attr->name, SCS_TELEMETRY_CONFIG_ATTRIBUTE_head_position) == 0 &&
                     attr->value.type == SCS_VALUE_TYPE_fvector)
            {
                g_telemetry.head_position = attr->value.value_fvector;
                g_telemetry.has_head_position = true;
                if (g_fmod != nullptr)
                {
                    g_fmod->set_head_default_position(
                        g_telemetry.head_position.x,
                        g_telemetry.head_position.y,
                        g_telemetry.head_position.z);
                }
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

    // 1. Focus, global Mute/Dim hotkeys, patch-independent FMOD Hook (also carries game_audio_paused)
    g_fmod->set_window_focused(is_game_window_focused());
    process_global_hotkeys();

    const auto hook_state = fmod_hook::read_state();
    g_fmod->apply_hook_acoustics_state(hook_state);
    if (!hook_state.active)
    {
        scs_sound_state_t mem_state{};
        const bool mem_ok = g_game_memory.read_sound_state(mem_state);
        g_fmod->apply_game_acoustics_state(mem_state, mem_ok);
    }

    // Never process telemetry events or pump audio while in Main Menu, Escape, СТО, Map, Garage, Dealer, or Alt+Tab!
    if (g_fmod->is_effectively_paused())
    {
        g_fmod->tick_paused(dt);
        return;
    }

    float h_turns = g_telemetry.head_offset.orientation.heading;
    if (h_turns > 0.5f) h_turns -= 1.0f;
    else if (h_turns < -0.5f) h_turns += 1.0f;
    const float yaw_rad = h_turns * 6.2831853f;
    const float pitch_rad = std::clamp(g_telemetry.head_offset.orientation.pitch, -0.25f, 0.25f) * 6.2831853f;
    g_fmod->set_head_state(
        g_telemetry.head_offset.position.x,
        g_telemetry.head_offset.position.y,
        g_telemetry.head_offset.position.z,
        yaw_rad,
        pitch_rad);

    // 2. Engine, Exhaust & Turbo (4-state FSM: 0=off, 1=cranking/starter, 2=running, 3=shutting down)
    // Primary: exact ETS2 game_actor_u::engine_state (0ms starter cranking + authentic bank shutdown!)
    // Fallback: pure SCS Telemetry 4-state FSM (instant starter detection via RPM rise while stationary/neutral,
    //           immune to wheel-driven RPM when coasting in gear with engine turned off!).
    scs_actor_state_t actor{};
    const bool actor_ok = g_game_memory.read_actor_state(actor, g_telemetry.electric_enabled, g_telemetry.engine_enabled);

    const float raw_rpm = std::max(g_telemetry.rpm, 0.0f);
    const bool coasting_in_gear = (!g_telemetry.engine_enabled) &&
                                  (std::fabs(g_telemetry.speed) >= 1.5f) &&
                                  (g_telemetry.gear != 0) &&
                                  (g_telemetry.effective_clutch < 0.5f);

    uint32_t next_phase = g_engine_phase;
    if (actor_ok)
    {
        next_phase = actor.engine_state; // 0=off, 1=cranking, 2=running, 3=shutting down
    }
    else
    {
        if (g_telemetry.engine_enabled)
        {
            next_phase = 2u;
            g_crank_idle_timer = 0.0f;
        }
        else if (g_engine_phase == 2u)
        {
            // Engine just turned OFF -> enter SHUTTING_DOWN immediately!
            next_phase = 3u;
        }
        else if (g_engine_phase == 1u)
        {
            // Still cranking starter while RPM stays alive; abort cleanly if key released before ignition
            if (raw_rpm < 15.0f)
            {
                g_crank_idle_timer += dt;
                if (g_crank_idle_timer >= 0.35f)
                {
                    next_phase = 3u;
                }
            }
            else
            {
                g_crank_idle_timer = 0.0f;
            }
        }
        else if (g_engine_phase == 0u)
        {
            // Instant 0ms starter crank detection: ignition on + RPM begins climbing while NOT coasting in gear!
            const bool starter_cranking =
                g_telemetry.electric_enabled &&
                !coasting_in_gear &&
                (raw_rpm > 15.0f) &&
                (raw_rpm > g_prev_telem_rpm + 2.0f || raw_rpm > 45.0f);
            if (starter_cranking)
            {
                next_phase = 1u;
                g_crank_idle_timer = 0.0f;
            }
        }
    }
    g_prev_telem_rpm = raw_rpm;

    const bool was_active = (g_engine_phase == 1u || g_engine_phase == 2u);
    const bool is_active = (next_phase == 1u || next_phase == 2u);

    // Start transition (0 -> 1 or 0 -> 2, or restart during shutdown tail)
    if (is_active && !was_active)
    {
        g_shutdown_timer = 0.0f;
        g_post_stop_timer = 0.0f;
        g_engine_run_time = 0.0f;
        g_engine_events_stopped = false;
        g_fmod->set_global_parameter("engine_on", 1.0f);
        g_fmod->set_global_parameter("play", 1.0f);
        g_fmod->set_slot_parameter("engine", "play", 1.0f);
        g_fmod->set_slot_parameter("exhaust", "play", 1.0f);
        g_fmod->set_slot_parameter("turbo", "play", 1.0f);
        g_fmod->set_slot_state("engine", true);
        g_fmod->set_slot_state("exhaust", true);
        g_fmod->set_slot_state("turbo", true);
    }
    // Shutdown transition (1/2 -> 3 or 1/2 -> 0): trigger the bank's authentic Stop/Shutdown audio sample!
    else if (!is_active && was_active)
    {
        g_shutdown_timer = 0.0f;
        g_post_stop_timer = 0.0f;
        g_engine_events_stopped = false;
        g_fmod->set_global_parameter("engine_on", 0.0f);
        g_fmod->set_global_parameter("play", 0.0f);
        g_fmod->set_slot_parameter("engine", "play", 0.0f);
        g_fmod->set_slot_parameter("exhaust", "play", 0.0f);
        g_fmod->set_slot_parameter("turbo", "play", 0.0f);
    }

    g_engine_phase = next_phase;

    float audio_rpm = 0.0f;
    float audio_load = 0.0f;
    float audio_brake = 0.0f;

    if (is_active)
    {
        audio_rpm = raw_rpm;
        audio_load = (next_phase == 2u) ? std::clamp(g_telemetry.effective_throttle, 0.0f, 1.0f) : 0.0f;
        audio_brake = should_engine_brake_sound_play() ? 1.0f : 0.0f;

        if (actor_ok && actor.has_turbo)
        {
            g_turbo_pressure = actor.turbo_pressure;
        }
        else
        {
            const float norm_rpm = std::clamp(audio_rpm / std::max(g_telemetry.rpm_limit, 1800.0f), 0.0f, 1.0f);
            const float target_turbo = (next_phase == 2u)
                                           ? std::clamp(norm_rpm * (0.25f + 0.75f * audio_load), 0.0f, 1.0f)
                                           : 0.0f;
            const float spool_rate = (target_turbo > g_turbo_pressure) ? 3.5f : 2.2f;
            g_turbo_pressure += (target_turbo - g_turbo_pressure) * std::clamp(dt * spool_rate, 0.0f, 1.0f);
        }

        if (next_phase == 2u)
        {
            g_engine_run_time += dt;
            if (g_engine_run_time >= 2.0f)
            {
                g_fmod->mark_engine_ran();
            }
        }
    }
    else
    {
        // Engine is shutting down (3) or off (0):
        // Do NOT slam RPM to 0 or call stop() early! Let the bank's own Stop/Shutdown sample play completely.
        // Only cap wheel-driven coasting RPM (when rolling in gear) so the dead engine never revs up.
        g_turbo_pressure = std::max(0.0f, g_turbo_pressure - dt * 5.0f);

        if (!g_engine_events_stopped)
        {
            audio_rpm = coasting_in_gear ? std::min(raw_rpm, 620.0f) : raw_rpm;
            g_shutdown_timer += dt;

            const bool engine_still_playing = g_fmod->is_slot_playing("engine");
            if (!engine_still_playing && g_shutdown_timer >= 0.25f)
            {
                // FMOD finished the bank's natural Shutdown sample!
                g_engine_events_stopped = true;
                g_post_stop_timer = 0.0f;
                if (!actor_ok) g_engine_phase = 0u;
            }
            else if (g_shutdown_timer >= 3.8f)
            {
                // Safety net only for broken non-standard banks that lack a Stop region
                g_fmod->set_slot_state("engine", false);
                g_fmod->set_slot_state("exhaust", false);
                g_fmod->set_slot_state("turbo", false);
                g_engine_events_stopped = true;
                g_post_stop_timer = 0.0f;
                if (!actor_ok) g_engine_phase = 0u;
            }
        }
        else
        {
            audio_rpm = 0.0f;
            g_post_stop_timer += dt;
            if (g_post_stop_timer >= 0.55f)
            {
                g_fmod->maybe_auto_reload_on_engine_off();
            }
        }
    }

    const bool engine_running = is_active;
    g_was_engine_running = engine_running;

    g_fmod->set_slot_parameter("engine", "rpm", audio_rpm);
    g_fmod->set_slot_parameter("exhaust", "rpm", audio_rpm);
    g_fmod->set_slot_parameter("engine", "load", audio_load);
    g_fmod->set_slot_parameter("exhaust", "load", audio_load);
    g_fmod->set_slot_parameter("turbo", "turbo", g_turbo_pressure);
    g_fmod->set_slot_parameter("engine", "brake", audio_brake);
    g_fmod->update_telemetry_cache(audio_rpm, audio_load, g_turbo_pressure);

    // Electric ignition key clicks (and stop any warning/electronic loops immediately when ignition turns off)
    if (g_telemetry.electric_enabled != g_was_electric_on)
    {
        g_fmod->set_slot_state(g_telemetry.electric_enabled ? "keys_start" : "keys_stop", true);
        if (!g_telemetry.electric_enabled)
        {
            g_fmod->set_slot_state("air_warning", false);
            g_fmod->set_slot_state("warning_generic", false);
            g_fmod->set_slot_state("reverse", false);
            g_is_air_warning_playing = false;
            g_is_reverse_playing = false;
        }
        g_was_electric_on = g_telemetry.electric_enabled;
    }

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
    ss << "[TS-Sound-Studio v" << common::plugin_version << "] Initializing SCS Telemetry + FMOD plugin for game '"
       << game_id << "'";
    g_scs_log(SCS_LOG_TYPE_message, ss.str().c_str());

    // Safely locate ETS2/ATS sound_library_t (read-only) for live continuous window_pos & cabin_out tracking.
    // Never fails plugin init if a future game update changes the signature (gracefully falls back to head_offset).
    if (g_game_memory.scan_sound_system())
    {
        ss.str("");
        ss << "[TS-Sound-Studio] Direct sound_library_t tracking active (RVA 0x"
           << std::hex << g_game_memory.sound_system_rva() << ")";
        g_scs_log(SCS_LOG_TYPE_message, ss.str().c_str());
    }
    else
    {
        g_scs_log(SCS_LOG_TYPE_warning,
                  "[TS-Sound-Studio] sound_library_t signature not matched for this game build — using head_offset lean-out fallback");
    }

    if (g_game_memory.scan_game_actor())
    {
        g_scs_log(SCS_LOG_TYPE_message, "[TS-Sound-Studio] Direct game_actor_u engine_state tracking active (0ms starter/shutdown)");
    }
    else
    {
        g_scs_log(SCS_LOG_TYPE_message, "[TS-Sound-Studio] game_actor_u signature not matched — using 4-state SCS Telemetry engine FSM");
    }

    const bool events_ok =
        (version_params->register_for_event(SCS_TELEMETRY_EVENT_configuration, telemetry_configuration, nullptr) == SCS_RESULT_ok) &&
        (version_params->register_for_event(SCS_TELEMETRY_EVENT_paused, telemetry_pause, nullptr) == SCS_RESULT_ok) &&
        (version_params->register_for_event(SCS_TELEMETRY_EVENT_started, telemetry_pause, nullptr) == SCS_RESULT_ok) &&
        (version_params->register_for_event(SCS_TELEMETRY_EVENT_frame_start, telemetry_frame_start, nullptr) == SCS_RESULT_ok) &&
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
        g_game_memory.init_module_info();
    }
    return TRUE;
}
