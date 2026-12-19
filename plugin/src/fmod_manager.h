#pragma once

#include <chrono>
#include <filesystem>
#include <memory>
#include <string>
#include <unordered_map>
#include <vector>

#include <scssdk/scssdk.h>
#include "fmod/fmod_studio.hpp"
#include "config.h"
#include "fmod_event.h"

struct audio_driver_info_t
{
    int index = 0;
    std::string name;
};

class fmod_manager
{
    FMOD::System* core_system_ = nullptr;
    FMOD::Studio::System* system_ = nullptr;
    FMOD::Studio::Bank* master_bank_ = nullptr;
    std::vector<FMOD::Studio::Bank*> loaded_mod_banks_;
    std::vector<std::string> loaded_bank_names_;

    // Software DSP chain: Master Bass EQ + Pure Butterworth 24dB/oct Lowpass (Q=0.707) + Subtle Stereo Pan
    FMOD::ChannelGroup* master_channel_group_ = nullptr;
    FMOD::ChannelGroup* muffle_target_group_ = nullptr;
    FMOD::DSP* dsp_three_eq_ = nullptr;
    FMOD::DSP* dsp_cabin_muffle_ = nullptr;
    FMOD::DSP* dsp_pan_ = nullptr;

    scs_log_t scs_log_ = nullptr;
    std::filesystem::path plugin_files_dir_;
    std::string game_id_ = "eut2";

    // Events by raw path (e.g. "engine/engine_dc16") and logical slot (e.g. "slot:engine")
    std::unordered_map<std::string, fmod_event> fmod_events_map_;
    std::unordered_map<std::string, std::string> logical_slot_map_;
    std::unordered_map<std::string, FMOD::Studio::Bus*> fmod_busses_map_;

    // Driver cache
    std::vector<audio_driver_info_t> drivers_;
    int current_driver_index_ = 0;

    // Runtime acoustics states (driven directly by ETS2 FMOD Hook + memory fallback + SCS head_offset telemetry)
    bool game_paused_ = true;       // SCS Telemetry SDK starts in paused state (Main Menu) until EVENT_started
    bool sim_time_paused_ = false;  // True when SCS paused_simulation_time stops advancing (Escape/СТО/Map/Garage)
    bool game_fmod_paused_ = false; // True when ETS2's own bus:/outside is paused (including Convoy pause menu)
    bool window_focused_ = true;
    bool runtime_muted_ = false;
    bool runtime_dimmed_ = false;
    bool mem_source_ok_ = false;
    uint32_t acoustics_source_mode_ = 0; // 0=HeadOffset, 1=FMOD Hook, 2=Memory fallback
    uint32_t fmod_hook_hits_ = 0;
    uint32_t muted_stock_mask_ = 0;
    bool camera_outside_ = false;
    bool interior_camera_ = true;
    int camera_mode_ = 1; // 1=Cabin, 2=Exterior, 5=Lean-out
    bool head_outside_cabin_ = false; // True when driver leans head out the window in Camera #1 (SCS head_offset)
    bool has_head_default_pos_ = false;
    float head_default_x_ = 0.0f;
    float head_default_y_ = 0.0f;
    float head_default_z_ = 0.0f;
    float head_offset_x_ = 0.0f;
    float head_offset_y_ = 0.0f;
    float head_offset_z_ = 0.0f;
    float head_yaw_rad_ = 0.0f;
    float head_pitch_rad_ = 0.0f;
    float focus_fade_gain_ = 0.0f;
    float current_window_open_ = 0.0f; // window_pos = max(wnd_left_, wnd_right_) in [0.0..1.0]
    float effective_open_ = 0.0f;      // max(cabin_out, max(wnd_left, wnd_right))
    float smooth_openness_ = 0.0f;     // ~150ms smoothed openness for click-free LPF & gain transitions
    float smooth_interior_gain_ = 1.0f;
    float smooth_pan_ = 0.0f;
    float current_cutoff_hz_ = 22000.0f;
    bool lpf_bypassed_ = true;
    float wnd_left_ = 0.0f;
    float wnd_right_ = 0.0f;
    float mem_cabin_out_ = 0.0f;
    bool engine_running_active_ = false;
    bool engine_ran_since_reload_ = false;
    bool has_auto_reloaded_ = false;
    std::chrono::steady_clock::time_point last_auto_reload_time_{};
    float last_rpm_ = 0.0f;
    float last_load_ = 0.0f;
    float last_turbo_ = 0.0f;

    // Bidirectional lock-free Windows Shared Memory: C++->Python acoustics status & Python->C++ live DSP sliders
    shared_acoustics_writer shared_acoustics_;
    shared_control_reader shared_control_;

    // Instant pause/СТО/Alt+Tab silence guard (covers Escape, Service, Garage, Map, Loading, Convoy menu & Alt+Tab)
    mutable std::recursive_mutex fmod_mutex_;
    std::atomic<bool> audio_hard_paused_{false};
    std::atomic<bool> watchdog_stop_{false};
    std::atomic<int64_t> last_tick_ms_{0};
    std::thread pause_watchdog_;

    // Current truck identity (from SCS_TELEMETRY_EVENT_configuration)
    std::string current_truck_id_;
    std::string current_truck_brand_id_;
    std::string current_truck_brand_;
    std::string current_truck_name_;
    std::string active_profile_key_ = "default";

    // Fast hot-reload file timestamps + sizes (150ms polling for instant live tuning in ETS2/ATS)
    std::chrono::steady_clock::time_point last_reload_check_{};
    std::chrono::steady_clock::time_point last_status_write_{};
    std::filesystem::file_time_type config_mtime_{};
    std::uintmax_t config_size_ = 0;
    std::filesystem::file_time_type selected_banks_mtime_{};
    std::uintmax_t selected_size_ = 0;
    std::filesystem::file_time_type reload_trigger_mtime_{};
    bool has_config_mtime_ = false;
    bool has_selected_mtime_ = false;
    bool has_trigger_mtime_ = false;
    bool status_dirty_ = true;

    // Internal helpers
    static int64_t steady_now_ms();
    static bool is_process_window_focused();
    bool is_effectively_paused_locked() const;
    void apply_pause_silence_locked(bool paused);
    void start_pause_watchdog();
    void stop_pause_watchdog();
    void watchdog_loop();
    void refresh_audio_drivers();
    void apply_audio_device();
    void register_standard_scs_buses();
    void lock_raw_fmod_global_params();
    void setup_dsp_chain();
    void attach_cabin_muffle_dsp();
    void release_dsp_chain();
    void sanitize_master_bank_dsps(bool lock_buses = false);
    void apply_3d_source_positions();
    void update_3d_listener();
    void update_stock_bus_muting();
    void poll_live_control_shm();
    void publish_shared_acoustics(bool connected = true);
    void unload_mod_banks();
    std::vector<std::string> resolve_banks_for_truck(std::string& out_profile_key) const;
    std::vector<std::string> read_selected_banks_txt() const;
    bool load_bank_list(const std::vector<std::string>& bank_names);
    void load_guids_for_bank(const std::string& bank_name, FMOD::Studio::Bank* bank);
    void resolve_slot_for_bank(const std::string& bank_name,
                               const std::unordered_map<std::string, std::string>& bank_events);
    static std::string normalize_event_path(const std::string& raw);
    static bool match_event_target(const std::string& target,
                                   const std::unordered_map<std::string, std::string>& bank_events,
                                   std::string& out_matched_key);
    void apply_category_volumes();
    void update_master_gain(float dt);
    void update_acoustics(float dt);
    void update_dsp_parameters();
    void capture_file_mtimes();
    bool has_files_changed();

public:
    std::unique_ptr<::config> config;

    fmod_manager(scs_log_t scs_log, const std::string& game_id);
    ~fmod_manager();

    bool init();

    // State controls
    void set_game_paused(bool paused);
    void set_sim_time_paused(bool paused);
    void set_window_focused(bool focused);
    void toggle_mute();
    void toggle_dim();
    void set_muted(bool muted);
    void set_dimmed(bool dimmed);
    bool is_muted() const { return runtime_muted_; }
    bool is_dimmed() const { return runtime_dimmed_; }
    bool is_game_paused() const { return game_paused_; }
    bool is_effectively_paused() const;

    // Patch-independent FMOD Hook (primary) + memory fallback + SCS head_offset lean-out
    void apply_hook_acoustics_state(const fmod_hook::intercepted_state_t& state);
    void apply_game_acoustics_state(const scs_sound_state_t& state, bool mem_valid);
    void set_head_default_position(float x, float y, float z);
    void set_head_state(float off_x, float off_y, float off_z, float yaw_rad, float pitch_rad);
    bool is_outside() const { return camera_outside_ || head_outside_cabin_; }
    bool is_head_outside_cabin() const { return head_outside_cabin_; }
    float get_window_left() const { return wnd_left_; }
    float get_window_right() const { return wnd_right_; }

    // Truck configuration callback
    void on_truck_changed(const std::string& truck_id,
                          const std::string& brand_id,
                          const std::string& brand,
                          const std::string& name);

    // Event & parameter helpers (supports both logical slots like "engine" and raw paths)
    fmod_event* get_slot_event(const std::string& slot_or_path);
    FMOD::Studio::Bus* get_bus(const char* name);

    FMOD_RESULT set_global_parameter(const char* param_name, float value) const;
    FMOD_RESULT set_slot_parameter(const std::string& slot_or_path, const char* param_name, float value);
    FMOD_RESULT set_slot_state(const std::string& slot_or_path, bool state, bool only_when_stopped = false);
    FMOD_RESULT stop_slot_immediate(const std::string& slot_or_path);
    bool is_slot_playing(const std::string& slot_or_path);
    FMOD_RESULT set_bus_volume(const char* bus_name, float value);
    FMOD_RESULT pause_bus(const char* bus_name, bool state);

    // Anti-underwater automatic bank refresh when engine has been shut off cleanly
    void mark_engine_ran();
    void maybe_auto_reload_on_engine_off();

    // Per-frame tick & fast 150ms live hot-reload
    void update_telemetry_cache(float rpm, float load, float turbo);
    void tick_paused(float dt);
    void tick(float dt, bool engine_running);
    void check_hot_reload();
    void reload_banks_for_current_truck();
    void write_runtime_status(bool connected = true);
};
