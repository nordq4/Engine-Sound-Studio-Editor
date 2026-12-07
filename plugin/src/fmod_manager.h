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

struct input_bindings_snapshot_t
{
    int mute_vk = 0;
    int dim_vk = 0;
    bool dsp_enabled = false;
    bool camera_tracking = false;
    int win_toggle_vk = 0;
    int win_l_open_vk = 0;
    int win_l_close_vk = 0;
    int win_r_open_vk = 0;
    int win_r_close_vk = 0;
    int cam_vks[10] = {0}; // 0..8 = cam0..cam8, 9 = camcycle
};

class fmod_manager
{
    FMOD::System* core_system_ = nullptr;
    FMOD::Studio::System* system_ = nullptr;
    FMOD::Studio::Bank* master_bank_ = nullptr;
    std::vector<FMOD::Studio::Bank*> loaded_mod_banks_;
    std::vector<std::string> loaded_bank_names_;

    // Software DSP chain: Master Bass EQ + Dedicated Exterior Bus Cabin Muffling & Stereo Pan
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

    // Runtime states
    bool game_paused_ = false;
    bool window_focused_ = true;
    bool runtime_muted_ = false;
    bool runtime_dimmed_ = false;
    bool camera_outside_ = false;
    int camera_mode_ = 1; // 1=Cabin, 2=Chase, 3=Top, 4=Roof, 5=LeanOut, 6=Bumper, 7=Wheel, 8=Cine, 0=Free
    float head_yaw_rad_ = 0.0f;
    float head_pitch_rad_ = 0.0f;
    float focus_fade_gain_ = 1.0f;
    float current_window_open_ = 0.0f;
    float smooth_openness_ = 0.0f;
    float smooth_interior_gain_ = 1.0f;
    float smooth_pan_ = 0.0f;
    float current_cutoff_hz_ = 18000.0f;
    float wnd_left_ = 0.0f;
    float wnd_right_ = 0.0f;
    bool engine_running_active_ = false;
    float last_rpm_ = 0.0f;
    float last_load_ = 0.0f;
    float last_turbo_ = 0.0f;

    // Auto-detected ETS2/ATS controls.sii window & camera keys (fallback when config keys are blank or invalid)
    std::string auto_win_left_open_;
    std::string auto_win_left_close_;
    std::string auto_win_right_open_;
    std::string auto_win_right_close_;
    std::unordered_map<std::string, std::string> auto_camera_keys_;
    std::string controls_source_;

    // Thread-safe snapshot of resolved VK bindings for the dedicated 60 Hz background key listener thread
    mutable std::mutex bindings_mutex_;
    input_bindings_snapshot_t bindings_snapshot_{};

    // Redundant live_input.json fallback (from Python GlobalKeyListener) when no direct C++ key event occurred recently
    std::chrono::steady_clock::time_point last_direct_input_time_{};
    bool has_direct_input_ = false;
    std::chrono::steady_clock::time_point last_live_input_check_{};
    int64_t last_live_input_seq_ = -1;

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
    void refresh_audio_drivers();
    void apply_audio_device();
    void register_standard_scs_buses();
    void setup_dsp_chain();
    void attach_cabin_muffle_dsp();
    void release_dsp_chain();
    void sanitize_master_bank_dsps(bool lock_buses = false);
    void apply_3d_source_positions();
    void update_3d_listener();
    void auto_detect_window_keys_from_scs();
    void refresh_input_bindings_snapshot();
    void check_live_input_file();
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
    void set_window_focused(bool focused);
    void toggle_mute();
    void toggle_dim();
    void set_muted(bool muted);
    void set_dimmed(bool dimmed);
    bool is_muted() const { return runtime_muted_; }
    bool is_dimmed() const { return runtime_dimmed_; }
    bool is_game_paused() const { return game_paused_; }

    // Camera, head rotation & window state for single-path smooth cabin acoustics & 3D perspective
    void set_camera_outside(bool outside);
    void set_camera_mode(int mode);
    void cycle_camera_mode();
    bool is_camera_outside() const { return camera_outside_; }
    int get_camera_mode() const { return camera_mode_; }
    void set_head_rotation(float yaw_rad, float pitch_rad);
    void set_window_positions(float left, float right);
    void toggle_windows_open();
    float get_window_left() const { return wnd_left_; }
    float get_window_right() const { return wnd_right_; }
    std::string get_effective_window_key(int which) const; // 0=L_open, 1=L_close, 2=R_open, 3=R_close
    std::string get_effective_camera_key(int slot) const;  // 0..8 = cam0..cam8, 9 = camcycle
    input_bindings_snapshot_t get_input_bindings_snapshot() const;
    void mark_direct_input_activity();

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
    FMOD_RESULT set_bus_volume(const char* bus_name, float value);
    FMOD_RESULT pause_bus(const char* bus_name, bool state);

    // Per-frame tick & fast 150ms live hot-reload
    void update_telemetry_cache(float rpm, float load, float turbo);
    void tick(float dt, bool engine_running);
    void check_hot_reload();
    void reload_banks_for_current_truck();
    void write_runtime_status(bool connected = true);
};
