#include "pch.h"
#include "config.h"

namespace fs = std::filesystem;
using json = nlohmann::json;

config::config(const scs_log_t scs_log, const fs::path& plugin_files_dir)
    : scs_log_(scs_log)
    , config_path_(plugin_files_dir / "config.json")
    , legacy_sound_levels_path_(plugin_files_dir / "sound_levels.txt")
{
}

bool config::load_config()
{
    if (!fs::exists(config_path_))
    {
        // Try migrating legacy sound_levels.txt if present
        if (fs::exists(legacy_sound_levels_path_))
        {
            std::ifstream legacy(legacy_sound_levels_path_);
            if (legacy.is_open())
            {
                try
                {
                    json lj;
                    legacy >> lj;
                    volumes.master = get_or<float>(lj, "master", volumes.master);
                    volumes.engine = get_or<float>(lj, "engine", volumes.engine);
                    volumes.exhaust = get_or<float>(lj, "exhaust", volumes.exhaust);
                    volumes.turbo = get_or<float>(lj, "turbo", volumes.turbo);
                    volumes.interior = get_or<float>(lj, "interior", volumes.interior);
                    volumes.navigation = get_or<float>(lj, "navigation", volumes.navigation);
                    volumes.environment = get_or<float>(lj, "exterior_when_windows_closed", volumes.environment);
                    scs_log_(SCS_LOG_TYPE_message, "[TS-Sound-Studio] Migrated legacy sound_levels.txt to config.json");
                }
                catch (...)
                {
                }
            }
        }
        save_config();
        return true;
    }

    std::ifstream file(config_path_);
    if (!file.is_open())
    {
        scs_log_(SCS_LOG_TYPE_error, "[TS-Sound-Studio] Could not open config.json for reading");
        return false;
    }

    json j;
    try
    {
        file >> j;
    }
    catch (const json::parse_error& e)
    {
        std::string msg = std::string("[TS-Sound-Studio] JSON parse error in config.json: ") + e.what();
        scs_log_(SCS_LOG_TYPE_error, msg.c_str());
        return false;
    }

    version = get_or<uint32_t>(j, "config_version", current_config_version_);
    plugin_muted = get_or<bool>(j, "plugin_muted", false);
    plugin_dimmed = get_or<bool>(j, "plugin_dimmed", false);
    dim_percent = std::clamp(get_or<float>(j, "dim_percent", 60.0f), 0.0f, 95.0f);
    mute_hotkey = get_or<std::string>(j, "mute_hotkey", "F8");
    dim_hotkey = get_or<std::string>(j, "dim_hotkey", "F9");
    auto_mute_pause_alttab = get_or<bool>(j, "auto_mute_pause_alttab", true);

    if (j.contains("audio_device") && j["audio_device"].is_object())
    {
        const auto& ad = j["audio_device"];
        audio_device_index = get_or<int>(ad, "index", -1);
        audio_device_name = get_or<std::string>(ad, "name", "");
    }

    if (j.contains("volumes") && j["volumes"].is_object())
    {
        const auto& v = j["volumes"];
        volumes.master = std::clamp(get_or<float>(v, "master", volumes.master), 0.0f, 2.0f);
        volumes.engine = std::clamp(get_or<float>(v, "engine", volumes.engine), 0.0f, 2.0f);
        volumes.exhaust = std::clamp(get_or<float>(v, "exhaust", volumes.exhaust), 0.0f, 2.0f);
        volumes.turbo = std::clamp(get_or<float>(v, "turbo", volumes.turbo), 0.0f, 2.0f);
        volumes.brakes = std::clamp(get_or<float>(v, "brakes", volumes.brakes), 0.0f, 2.0f);
        volumes.interior = std::clamp(get_or<float>(v, "interior", volumes.interior), 0.0f, 2.0f);
        volumes.warnings = std::clamp(get_or<float>(v, "warnings", volumes.warnings), 0.0f, 2.0f);
        volumes.navigation = std::clamp(get_or<float>(v, "navigation", volumes.navigation), 0.0f, 2.0f);
        volumes.environment = std::clamp(get_or<float>(v, "environment", volumes.environment), 0.0f, 2.0f);
    }

    if (j.contains("dsp") && j["dsp"].is_object())
    {
        const auto& d = j["dsp"];
        dsp.enabled = get_or<bool>(d, "enabled", false);
        dsp.camera_tracking = get_or<bool>(d, "camera_tracking", false);
        dsp.cabin_muffle_hz = std::clamp(get_or<float>(d, "cabin_muffle_hz", 750.0f), 200.0f, 6000.0f);
        dsp.open_window_hz = std::clamp(get_or<float>(d, "open_window_hz", 18000.0f), 3000.0f, 20000.0f);
        dsp.muffle_strength = std::clamp(get_or<float>(d, "muffle_strength", 0.80f), 0.0f, 1.0f);
        dsp.bass_gain_db = std::clamp(get_or<float>(d, "bass_gain_db", 0.0f), -12.0f, 15.0f);
        dsp.low_crossover_hz = std::clamp(get_or<float>(d, "low_crossover_hz", 180.0f), 60.0f, 600.0f);
        dsp.window_bass_comp_db = std::clamp(get_or<float>(d, "window_bass_comp_db", 3.5f), 0.0f, 12.0f);
        dsp.tin_can_cut_db = std::clamp(get_or<float>(d, "tin_can_cut_db", 4.5f), 0.0f, 15.0f);
        dsp.window_open_override = get_or<float>(d, "window_open_override", -1.0f);
        dsp.window_toggle_key = get_or<std::string>(d, "window_toggle_key", "");
        dsp.window_left_open_key = get_or<std::string>(d, "window_left_open_key", "");
        dsp.window_left_close_key = get_or<std::string>(d, "window_left_close_key", "");
        dsp.window_right_open_key = get_or<std::string>(d, "window_right_open_key", "");
        dsp.window_right_close_key = get_or<std::string>(d, "window_right_close_key", "");
        dsp.camera_keys.clear();
        if (d.contains("camera_keys") && d["camera_keys"].is_object())
        {
            for (auto cit = d["camera_keys"].begin(); cit != d["camera_keys"].end(); ++cit)
            {
                if (cit.value().is_string())
                {
                    const auto val = common::trim(cit.value().get<std::string>());
                    if (!val.empty())
                    {
                        dsp.camera_keys[common::to_lower(cit.key())] = val;
                    }
                }
            }
        }
    }

    default_banks.clear();
    if (j.contains("default_banks") && j["default_banks"].is_array())
    {
        for (const auto& item : j["default_banks"])
        {
            if (item.is_string())
            {
                const auto name = common::trim(item.get<std::string>());
                if (!name.empty()) default_banks.push_back(name);
            }
        }
    }

    truck_profiles.clear();
    if (j.contains("truck_profiles") && j["truck_profiles"].is_object())
    {
        for (auto it = j["truck_profiles"].begin(); it != j["truck_profiles"].end(); ++it)
        {
            std::vector<std::string> banks;
            if (it.value().is_array())
            {
                for (const auto& b : it.value())
                {
                    if (b.is_string())
                    {
                        const auto name = common::trim(b.get<std::string>());
                        if (!name.empty()) banks.push_back(name);
                    }
                }
            }
            if (!banks.empty())
            {
                truck_profiles[common::to_lower(it.key())] = std::move(banks);
            }
        }
    }

    event_mapping.clear();
    if (j.contains("event_mapping") && j["event_mapping"].is_object())
    {
        for (auto it = j["event_mapping"].begin(); it != j["event_mapping"].end(); ++it)
        {
            if (!it.value().is_object()) continue;
            std::unordered_map<std::string, std::string> bank_map;
            for (auto mit = it.value().begin(); mit != it.value().end(); ++mit)
            {
                if (mit.value().is_string())
                {
                    bank_map[common::to_lower(mit.key())] = common::trim(mit.value().get<std::string>());
                }
            }
            event_mapping[it.key()] = std::move(bank_map);
        }
    }

    return true;
}

bool config::save_config() const
{
    std::error_code ec;
    fs::create_directories(config_path_.parent_path(), ec);

    std::ofstream file(config_path_, std::ios::trunc);
    if (!file.is_open())
    {
        scs_log_(SCS_LOG_TYPE_error, "[TS-Sound-Studio] Could not open config.json for writing");
        return false;
    }

    nlohmann::ordered_json j;
    j["config_version"] = current_config_version_;
    j["plugin_muted"] = plugin_muted;
    j["plugin_dimmed"] = plugin_dimmed;
    j["dim_percent"] = dim_percent;
    j["mute_hotkey"] = mute_hotkey;
    j["dim_hotkey"] = dim_hotkey;
    j["auto_mute_pause_alttab"] = auto_mute_pause_alttab;
    j["audio_device"] = {
        {"index", audio_device_index},
        {"name", audio_device_name}
    };
    j["volumes"] = {
        {"master", volumes.master},
        {"engine", volumes.engine},
        {"exhaust", volumes.exhaust},
        {"turbo", volumes.turbo},
        {"brakes", volumes.brakes},
        {"interior", volumes.interior},
        {"warnings", volumes.warnings},
        {"navigation", volumes.navigation},
        {"environment", volumes.environment}
    };
    j["dsp"] = {
        {"enabled", dsp.enabled},
        {"camera_tracking", dsp.camera_tracking},
        {"cabin_muffle_hz", dsp.cabin_muffle_hz},
        {"open_window_hz", dsp.open_window_hz},
        {"muffle_strength", dsp.muffle_strength},
        {"bass_gain_db", dsp.bass_gain_db},
        {"low_crossover_hz", dsp.low_crossover_hz},
        {"window_bass_comp_db", dsp.window_bass_comp_db},
        {"tin_can_cut_db", dsp.tin_can_cut_db},
        {"window_open_override", dsp.window_open_override},
        {"window_toggle_key", dsp.window_toggle_key},
        {"window_left_open_key", dsp.window_left_open_key},
        {"window_left_close_key", dsp.window_left_close_key},
        {"window_right_open_key", dsp.window_right_open_key},
        {"window_right_close_key", dsp.window_right_close_key},
        {"camera_keys", dsp.camera_keys}
    };
    j["default_banks"] = default_banks;

    nlohmann::ordered_json tp = nlohmann::ordered_json::object();
    for (const auto& [k, v] : truck_profiles)
    {
        tp[k] = v;
    }
    j["truck_profiles"] = tp;

    nlohmann::ordered_json em = nlohmann::ordered_json::object();
    for (const auto& [bank, mapping] : event_mapping)
    {
        nlohmann::ordered_json m = nlohmann::ordered_json::object();
        for (const auto& [slot, ev] : mapping)
        {
            m[slot] = ev;
        }
        em[bank] = m;
    }
    j["event_mapping"] = em;

    file << j.dump(4);
    file.close();
    return true;
}
