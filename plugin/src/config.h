#pragma once

#include <filesystem>
#include <string>
#include <unordered_map>
#include <vector>
#include <scssdk/scssdk.h>
#include "nlohmann/json.hpp"

struct volume_settings_t
{
    float master = 0.75f;
    float engine = 0.65f;
    float exhaust = 0.65f;
    float turbo = 0.55f;
    float brakes = 0.75f;
    float interior = 0.80f;
    float warnings = 0.80f;
    float navigation = 0.80f;
    float environment = 0.45f;
};

struct dsp_settings_t
{
    bool enabled = false;
    bool camera_tracking = false;
    float cabin_muffle_hz = 750.0f;
    float open_window_hz = 18000.0f;
    float muffle_strength = 0.80f;
    float bass_gain_db = 0.0f;
    float low_crossover_hz = 180.0f;
    float window_bass_comp_db = 3.5f;
    float tin_can_cut_db = 4.5f;
    // -1.0 means automatic tracking via window/camera keys; 0.0..1.0 forces a fixed window openness level
    float window_open_override = -1.0f;
    std::string window_toggle_key;
    std::string window_left_open_key;
    std::string window_left_close_key;
    std::string window_right_open_key;
    std::string window_right_close_key;
    // Optional custom camera keybinds read from controls.sii ("0".."8", "cycle")
    std::unordered_map<std::string, std::string> camera_keys;
};

class config
{
    static constexpr uint32_t current_config_version_ = 3;
    scs_log_t scs_log_;
    std::filesystem::path config_path_;
    std::filesystem::path legacy_sound_levels_path_;

    template <typename T>
    static T get_or(const nlohmann::json& j, const char* key, const T& fallback)
    {
        if (!j.is_object() || !j.contains(key) || j[key].is_null())
        {
            return fallback;
        }
        try
        {
            return j[key].get<T>();
        }
        catch (...)
        {
            return fallback;
        }
    }

public:
    uint32_t version = current_config_version_;

    // Global mute & quiet mode
    bool plugin_muted = false;
    bool plugin_dimmed = false;
    float dim_percent = 60.0f;
    std::string mute_hotkey = "F8";
    std::string dim_hotkey = "F9";

    // Auto-mute on Alt+Tab and pause
    bool auto_mute_pause_alttab = true;

    // Audio output device selection (-1 = system default / match by name)
    int audio_device_index = -1;
    std::string audio_device_name;

    // Per-category volumes
    volume_settings_t volumes;

    // DSP equalizer & open-window tin-can fix
    dsp_settings_t dsp;

    // Bank lists: global default and per-truck profiles
    // Key: truck_id (e.g. "daf.xf", "scania.s_2016") or brand_id (e.g. "daf", "scania")
    std::vector<std::string> default_banks;
    std::unordered_map<std::string, std::vector<std::string>> truck_profiles;

    // Custom GUID event mappings per bank
    // event_mapping[bank_name][logical_slot] = "event_path_or_leaf"
    std::unordered_map<std::string, std::unordered_map<std::string, std::string>> event_mapping;

    config(scs_log_t scs_log, const std::filesystem::path& plugin_files_dir);

    bool load_config();
    bool save_config() const;
    const std::filesystem::path& path() const { return config_path_; }
};
