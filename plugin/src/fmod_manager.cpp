#include "pch.h"
#include "fmod_manager.h"
#include <unordered_set>

namespace fs = std::filesystem;
using json = nlohmann::json;

namespace
{
    // Standard SCS + Max2712 + Slav Jerry + Kriechbaum event defaults per logical slot
    const std::unordered_map<std::string, std::vector<std::string>>& get_default_slot_candidates()
    {
        static const std::unordered_map<std::string, std::vector<std::string>> table = {
            {"engine", {"engine/engine", "engine", "engine1/engine"}},
            {"exhaust", {"engine/exhaust", "exhaust", "engine1/exhaust"}},
            {"turbo", {"engine/turbo", "turbo", "engine1/turbo"}},
            {"start_bad", {"engine/start_bad", "start_bad", "engine1/start_bad"}},
            {"air_brake", {"effects/air_brake", "interior/air_brake", "brake/air_brake"}},
            {"air_cutoff", {"effects/air_cutoff", "effects/air_cutoff_01", "interior/air_cutoff"}},
            {"air_gear", {"effects/air_gear", "effects/gear_air", "interior/air_gear"}},
            {"lift_axle", {"effects/lift_axle", "interior/stick_liftaxle"}},
            {"retarder", {"retarder/retarder", "effects/retarder"}},
            {"air_warning", {"interior/air_warning", "warnings/air_warning"}},
            {"park_brake", {"interior/stick_park_brake", "interior/park_brake"}},
            {"park_brake_off", {"interior/stick_park_brake_off", "interior/park_brake_off"}},
            {"blinker_on", {"interior/blinker_on"}},
            {"blinker_off", {"interior/blinker_off"}},
            {"stick_blinker", {"interior/stick_blinker"}},
            {"stick_blinker_off", {"interior/stick_blinker_off"}},
            {"stick_retarder", {"interior/stick_retarder"}},
            {"stick_high_beam", {"interior/stick_high_beam"}},
            {"stick_lights", {"interior/stick_lights"}},
            {"stick_wipers", {"interior/stick_wipers"}},
            {"stick_hazard_warning", {"interior/stick_hazard_warning"}},
            {"stick_light_horn", {"interior/stick_light_horn"}},
            {"window_move", {"interior/window_move"}},
            {"window_click", {"interior/window_click"}},
            {"keys_start", {"interior/keys_start", "interior/keys_start_2", "interior/start_beep"}},
            {"keys_stop", {"interior/keys_stop"}},
            {"wipers_up", {"interior/wipers_up"}},
            {"wipers_down", {"interior/wipers_down"}},
            {"horn", {"horn/horn_01", "horn/horn", "interior/horn"}},
            {"air_horn", {"horn/air_horn", "horn/air_horn_01"}},
            {"reverse", {"effects/reverse", "effects/reverse_01", "exterior/reverse"}},
            {"warning_generic", {"interior/warning_tone", "interior/light_warn", "interior/warning", "warnings/warning"}}
        };
        return table;
    }

    // Substring heuristics for non-standard mod packs (e.g. Max2712 engine_dc13 / engine_dc16 / exhaust_v8)
    const std::unordered_map<std::string, std::vector<std::string>>& get_heuristic_slot_tokens()
    {
        static const std::unordered_map<std::string, std::vector<std::string>> heuristics = {
            {"engine", {"engine/engine_", "engine_dc", "engine_v8", "engine_d", "engine/motor", "/engine"}},
            {"exhaust", {"engine/exhaust_", "exhaust_v8", "exhaust_straight", "/exhaust"}},
            {"turbo", {"engine/turbo_", "turbo_custom", "turbo_whistle", "/turbo"}},
            {"start_bad", {"/start_bad", "start_bad"}}
        };
        return heuristics;
    }

    bool is_effects_only_bank_name(const std::string& bank_name)
    {
        const std::string low = common::to_lower(bank_name);
        static const char* kTokens[] = {
            "_effects", "effects_", "_effect", "_fx", "interior", "cabin",
            "airbrake", "air_brake", "_brake", "_horn", "sound_fixes", "soundfixes"
        };
        for (const char* tok : kTokens)
        {
            if (low.find(tok) != std::string::npos) return true;
        }
        return false;
    }
}

fmod_manager::fmod_manager(const scs_log_t scs_log, const std::string& game_id)
    : scs_log_(scs_log)
    , game_id_(game_id)
{
}

fmod_manager::~fmod_manager()
{
    stop_pause_watchdog();
    std::lock_guard<std::recursive_mutex> lock(fmod_mutex_);
    publish_shared_acoustics(false);
    shared_acoustics_.close();
    shared_control_.close();
    fmod_hook::shutdown();
    write_runtime_status(false);
    unload_mod_banks();
    release_dsp_chain();

    if (master_bank_ != nullptr)
    {
        master_bank_->unload();
        master_bank_ = nullptr;
    }
    if (system_ != nullptr)
    {
        system_->release();
        system_ = nullptr;
    }
    CoUninitialize();
}

std::string fmod_manager::normalize_event_path(const std::string& raw)
{
    std::string s = common::trim(raw);
    const std::string prefix = "event:/";
    if (s.size() >= prefix.size() && common::to_lower(s.substr(0, prefix.size())) == prefix)
    {
        s = s.substr(prefix.size());
    }
    return s;
}

bool fmod_manager::match_event_target(const std::string& target,
                                      const std::unordered_map<std::string, std::string>& bank_events,
                                      std::string& out_matched_key)
{
    const std::string norm_target = normalize_event_path(target);
    if (norm_target.empty()) return false;

    // 1. Exact path match (never match AI remote/* events)
    const auto exact_it = bank_events.find(norm_target);
    if (exact_it != bank_events.end() && !common::is_remote_event(common::to_lower(exact_it->first)))
    {
        out_matched_key = norm_target;
        return true;
    }

    // 2. Case-insensitive full path or leaf name match (skip remote/* AI events!)
    const std::string lower_target = common::to_lower(norm_target);
    for (const auto& [ev_path, _guid] : bank_events)
    {
        const std::string lower_ev = common::to_lower(ev_path);
        if (common::is_remote_event(lower_ev)) continue;

        if (lower_ev == lower_target)
        {
            out_matched_key = ev_path;
            return true;
        }
        const auto slash = lower_ev.find_last_of('/');
        const std::string leaf = (slash == std::string::npos) ? lower_ev : lower_ev.substr(slash + 1);
        if (leaf == lower_target)
        {
            out_matched_key = ev_path;
            return true;
        }
    }

    return false;
}

void fmod_manager::refresh_audio_drivers()
{
    drivers_.clear();
    if (core_system_ == nullptr) return;

    int driver_count = 0;
    if (core_system_->getNumDrivers(&driver_count) != FMOD_OK) return;

    for (int i = 0; i < driver_count; ++i)
    {
        char device_name[256] = {0};
        if (core_system_->getDriverInfo(i, device_name, sizeof(device_name), nullptr, nullptr, nullptr, nullptr) == FMOD_OK)
        {
            drivers_.push_back({i, std::string(device_name)});
            std::string msg = "[TS-Sound-Studio] Output device[" + std::to_string(i) + "]: " + device_name;
            scs_log_(SCS_LOG_TYPE_message, msg.c_str());
        }
    }
    core_system_->getDriver(&current_driver_index_);
}

void fmod_manager::apply_audio_device()
{
    if (core_system_ == nullptr || config == nullptr) return;

    int driver_count = 0;
    if (core_system_->getNumDrivers(&driver_count) != FMOD_OK || driver_count <= 0) return;

    int target_index = -1;

    // Prefer matching by device name if specified (resilient to index changes across boots)
    if (!config->audio_device_name.empty())
    {
        const std::string wanted = common::to_lower(config->audio_device_name);
        for (int i = 0; i < driver_count; ++i)
        {
            char device_name[256] = {0};
            if (core_system_->getDriverInfo(i, device_name, sizeof(device_name), nullptr, nullptr, nullptr, nullptr) == FMOD_OK)
            {
                const std::string cand = common::to_lower(device_name);
                if (cand == wanted || cand.find(wanted) != std::string::npos || wanted.find(cand) != std::string::npos)
                {
                    target_index = i;
                    break;
                }
            }
        }
    }

    if (target_index < 0 && config->audio_device_index >= 0 && config->audio_device_index < driver_count)
    {
        target_index = config->audio_device_index;
    }

    if (target_index < 0)
    {
        target_index = 0;
    }

    if (target_index != current_driver_index_)
    {
        const FMOD_RESULT res = core_system_->setDriver(target_index);
        if (res == FMOD_OK)
        {
            current_driver_index_ = target_index;
            std::string msg = "[TS-Sound-Studio] Switched FMOD output driver to index " + std::to_string(target_index);
            scs_log_(SCS_LOG_TYPE_message, msg.c_str());
            status_dirty_ = true;
        }
        else
        {
            std::string msg = std::string("[TS-Sound-Studio] Failed to switch FMOD driver: ") + FMOD_ErrorString(res);
            scs_log_(SCS_LOG_TYPE_warning, msg.c_str());
        }
    }
}

void fmod_manager::register_standard_scs_buses()
{
    if (system_ == nullptr) return;

    // Official SCS ETS2/ATS master.bank bus GUIDs (works even without master.strings.bank or minimal .bank.guids)
    static const std::pair<const char*, const char*> kStandardScsBusGuids[] = {
        {"", "{e3504ea4-e791-43dd-af0b-beb87e487892}"},
        {"cabin", "{ef0877f2-ba09-411f-8f32-f431fc7e726e}"},
        {"cabin/interior", "{7fe623a8-a2f0-4ba8-ad2a-9cad68432851}"},
        {"cabin/window_left", "{760c0d67-622e-4543-9e94-1e7e37dfb798}"},
        {"cabin/window_out", "{de62340b-467e-4bc7-88e2-4cd8e9ec68fb}"},
        {"cabin/window_right", "{2f8f8562-8eeb-42d6-86a2-f0a5c036d7c2}"},
        {"outside", "{6d587f30-8142-44d2-917b-cbabedb2aa82}"},
        {"outside/exterior", "{5bddde98-7604-4833-81d7-df0b307a4295}"},
        {"outside/exterior/truck_engine", "{227ad6ae-7787-4c93-9cf8-207435ebe965}"},
        {"outside/exterior/truck_exhaust", "{a6fea95d-53c2-4734-b208-9d68bbd9a825}"},
        {"outside/exterior/truck_turbo", "{a6c1b930-360b-4c27-b5cc-26255a50f1f9}"},
        {"outside/exterior/truck_effects", "{d8d9330a-e2b2-4b37-816d-f0109b428471}"},
        {"outside/exterior/truck_noise", "{40329ee1-2dd0-4a5b-aef0-8924ffb03b95}"},
        {"game/navigation", "{336d263c-bbdc-49d3-8fab-77bf34f88544}"},
        {"game/ui", "{31d5e844-c381-4cf1-8012-7ab2dc0d11ec}"}
    };

    for (const auto& [bus_name, guid_str] : kStandardScsBusGuids)
    {
        if (fmod_busses_map_.find(bus_name) == fmod_busses_map_.end())
        {
            const FMOD_GUID guid = common::get_guid(guid_str);
            FMOD::Studio::Bus* bus = nullptr;
            if (system_->getBusByID(&guid, &bus) == FMOD_OK && bus != nullptr)
            {
                fmod_busses_map_[bus_name] = bus;
            }
        }
    }

    // Also try string-based resolution as fallback for custom non-SCS master.banks
    static const char* kFallbackBusPaths[] = {
        "",
        "outside",
        "exterior",
        "outside/exterior/truck_engine",
        "outside/exterior/truck_exhaust",
        "outside/exterior/truck_turbo",
        "outside/exterior/truck_effects",
        "outside/exterior/truck_noise",
        "cabin/interior",
        "game/navigation",
        "game/ui"
    };
    for (const char* bname : kFallbackBusPaths)
    {
        if (fmod_busses_map_.find(bname) == fmod_busses_map_.end())
        {
            const std::string full_path = std::string("bus:/") + bname;
            FMOD::Studio::Bus* bus = nullptr;
            if (system_->getBus(full_path.c_str(), &bus) == FMOD_OK && bus != nullptr)
            {
                fmod_busses_map_[bname] = bus;
            }
        }
    }

    // Permanently mute master.bank's 3 parallel window return buses so closed & open window signals
    // NEVER overlap or comb-filter on top of each other. We use a single clean direct exterior bus
    // (cabin_out = 1.0) plus our smooth Butterworth cabin-muffling DSP for zero-overlap acoustics.
    for (const char* rtn_name : {"cabin/window_out", "cabin/window_left", "cabin/window_right"})
    {
        if (auto* rtn_bus = get_bus(rtn_name))
        {
            rtn_bus->setMute(true);
        }
    }
}

void fmod_manager::lock_raw_fmod_global_params()
{
    // Lock standard master.bank global parameters to 1.0 (full open/outside raw signal)
    // so SCS's built-in tin-can cabin/window high-pass filter NEVER engages or strips bass!
    // All cabin muffling is done cleanly by our own zero-resonance Butterworth DSP on bus:/outside.
    set_global_parameter("wnd_left", 1.0f);
    set_global_parameter("wnd_right", 1.0f);
    set_global_parameter("cabin_out", 1.0f);
    set_global_parameter("cabin_type", 0.0f);
    set_global_parameter("surr_type", 0.0f);
    set_global_parameter("cabin_rot", 0.0f);
}

void fmod_manager::setup_dsp_chain()
{
    if (core_system_ == nullptr) return;

    if (core_system_->getMasterChannelGroup(&master_channel_group_) != FMOD_OK || master_channel_group_ == nullptr)
    {
        scs_log_(SCS_LOG_TYPE_warning, "[TS-Sound-Studio] Could not obtain FMOD Master ChannelGroup for DSP EQ");
        return;
    }

    // 1. Optional Master 3-Band Bass Boost EQ (12dB phase-clean slope; bypassed completely when bass_gain_db == 0)
    if (core_system_->createDSPByType(FMOD_DSP_TYPE_THREE_EQ, &dsp_three_eq_) == FMOD_OK && dsp_three_eq_ != nullptr)
    {
        dsp_three_eq_->setParameterInt(FMOD_DSP_THREE_EQ_CROSSOVERSLOPE, FMOD_DSP_THREE_EQ_CROSSOVERSLOPE_12DB);
        dsp_three_eq_->setParameterFloat(FMOD_DSP_THREE_EQ_HIGHCROSSOVER, 4000.0f);
        dsp_three_eq_->setParameterFloat(FMOD_DSP_THREE_EQ_LOWGAIN, 0.0f);
        dsp_three_eq_->setParameterFloat(FMOD_DSP_THREE_EQ_MIDGAIN, 0.0f);
        dsp_three_eq_->setParameterFloat(FMOD_DSP_THREE_EQ_HIGHGAIN, 0.0f);
        dsp_three_eq_->setBypass(true);
        master_channel_group_->addDSP(FMOD_CHANNELCONTROL_DSP_HEAD, dsp_three_eq_);
    }

    // 2. Warm Butterworth Cabin Muffling DSP (FMOD_DSP_TYPE_MULTIBAND_EQ, strictly NO resonance, NO High-Pass!):
    //    - Band A: LOWPASS_12DB, Q=0.707 (velvety natural cabin-glass roll-off, zero ringing/tin-can)
    //    - Band B: LOWSHELF @ 105 Hz, Q=0.707 (preserves deep V8/turbo sub-180Hz rumble inside closed cab)
    //    - Bands C/D/E: DISABLED
    // Attached strictly to bus:/outside (engine/exhaust/turbo/effects), NEVER touching bus:/cabin/interior!
    if (core_system_->createDSPByType(FMOD_DSP_TYPE_MULTIBAND_EQ, &dsp_cabin_muffle_) == FMOD_OK && dsp_cabin_muffle_ != nullptr)
    {
        dsp_cabin_muffle_->setParameterInt(FMOD_DSP_MULTIBAND_EQ_A_FILTER, FMOD_DSP_MULTIBAND_EQ_FILTER_LOWPASS_12DB);
        dsp_cabin_muffle_->setParameterFloat(FMOD_DSP_MULTIBAND_EQ_A_FREQUENCY, 2000.0f);
        dsp_cabin_muffle_->setParameterFloat(FMOD_DSP_MULTIBAND_EQ_A_Q, 0.707f);
        dsp_cabin_muffle_->setParameterFloat(FMOD_DSP_MULTIBAND_EQ_A_GAIN, 0.0f);

        dsp_cabin_muffle_->setParameterInt(FMOD_DSP_MULTIBAND_EQ_B_FILTER, FMOD_DSP_MULTIBAND_EQ_FILTER_LOWSHELF);
        dsp_cabin_muffle_->setParameterFloat(FMOD_DSP_MULTIBAND_EQ_B_FREQUENCY, 105.0f);
        dsp_cabin_muffle_->setParameterFloat(FMOD_DSP_MULTIBAND_EQ_B_Q, 0.707f);
        dsp_cabin_muffle_->setParameterFloat(FMOD_DSP_MULTIBAND_EQ_B_GAIN, 0.0f);

        dsp_cabin_muffle_->setParameterInt(FMOD_DSP_MULTIBAND_EQ_C_FILTER, FMOD_DSP_MULTIBAND_EQ_FILTER_DISABLED);
        dsp_cabin_muffle_->setParameterInt(FMOD_DSP_MULTIBAND_EQ_D_FILTER, FMOD_DSP_MULTIBAND_EQ_FILTER_DISABLED);
        dsp_cabin_muffle_->setParameterInt(FMOD_DSP_MULTIBAND_EQ_E_FILTER, FMOD_DSP_MULTIBAND_EQ_FILTER_DISABLED);

        dsp_cabin_muffle_->setBypass(true);
    }

    // 3. Subtle Directional Stereo Pan DSP (for open left/right window direction, head turn & lean-out camera)
    if (core_system_->createDSPByType(FMOD_DSP_TYPE_PAN, &dsp_pan_) == FMOD_OK && dsp_pan_ != nullptr)
    {
        dsp_pan_->setParameterInt(FMOD_DSP_PAN_MODE, FMOD_DSP_PAN_MODE_STEREO);
        dsp_pan_->setParameterFloat(FMOD_DSP_PAN_2D_STEREO_POSITION, 0.0f);
        dsp_pan_->setBypass(true);
    }

    scs_log_(SCS_LOG_TYPE_message, "[TS-Sound-Studio] Software DSP chain (Master Bass EQ + Butterworth 12dB LPF + 105Hz LowShelf + Stereo Pan) created");
}

void fmod_manager::attach_cabin_muffle_dsp()
{
    if (dsp_cabin_muffle_ == nullptr) return;

    // Attach strictly to bus:/outside (covers all truck_engine/exhaust/turbo/effects/noise sub-buses)
    // and NEVER touches bus:/cabin/interior (blinkers, sticks, buttons stay 100% crisp!).
    FMOD::ChannelGroup* desired_group = nullptr;
    const char* target_label = "Master ChannelGroup (fallback)";
    for (const char* candidate : {"outside", "outside/exterior"})
    {
        if (auto* bus = get_bus(candidate))
        {
            bus->lockChannelGroup();
            if (system_ != nullptr) system_->flushCommands();
            bus->getChannelGroup(&desired_group);
            if (desired_group != nullptr)
            {
                target_label = candidate;
                break;
            }
        }
    }
    if (desired_group == nullptr)
    {
        desired_group = master_channel_group_;
    }
    if (desired_group == nullptr || desired_group == muffle_target_group_) return;

    if (muffle_target_group_ != nullptr)
    {
        muffle_target_group_->removeDSP(dsp_cabin_muffle_);
        if (dsp_pan_ != nullptr) muffle_target_group_->removeDSP(dsp_pan_);
    }

    muffle_target_group_ = desired_group;
    muffle_target_group_->addDSP(FMOD_CHANNELCONTROL_DSP_HEAD, dsp_cabin_muffle_);
    if (dsp_pan_ != nullptr)
    {
        muffle_target_group_->addDSP(FMOD_CHANNELCONTROL_DSP_HEAD, dsp_pan_);
    }

    std::string msg = std::string("[TS-Sound-Studio] Attached Butterworth Cabin Muffle (Q=0.707 + 105Hz LowShelf) to bus:/") + target_label;
    scs_log_(SCS_LOG_TYPE_message, msg.c_str());
    update_dsp_parameters();
}

void fmod_manager::release_dsp_chain()
{
    if (dsp_pan_ != nullptr)
    {
        if (muffle_target_group_ != nullptr)
        {
            muffle_target_group_->removeDSP(dsp_pan_);
        }
        dsp_pan_->release();
        dsp_pan_ = nullptr;
    }

    if (dsp_cabin_muffle_ != nullptr)
    {
        if (muffle_target_group_ != nullptr)
        {
            muffle_target_group_->removeDSP(dsp_cabin_muffle_);
        }
        dsp_cabin_muffle_->release();
        dsp_cabin_muffle_ = nullptr;
        muffle_target_group_ = nullptr;
    }

    if (master_channel_group_ != nullptr)
    {
        if (dsp_three_eq_ != nullptr)
        {
            master_channel_group_->removeDSP(dsp_three_eq_);
            dsp_three_eq_->release();
            dsp_three_eq_ = nullptr;
        }
        master_channel_group_ = nullptr;
    }
}

void fmod_manager::sanitize_master_bank_dsps(const bool lock_buses)
{
    if (master_bank_ == nullptr || system_ == nullptr) return;

    int bus_count = 0;
    if (master_bank_->getBusCount(&bus_count) != FMOD_OK || bus_count <= 0) return;

    std::vector<FMOD::Studio::Bus*> buses(static_cast<size_t>(bus_count), nullptr);
    int actual_count = 0;
    if (master_bank_->getBusList(buses.data(), bus_count, &actual_count) != FMOD_OK) return;

    if (lock_buses)
    {
        for (int i = 0; i < actual_count; ++i)
        {
            if (buses[i] != nullptr)
            {
                buses[i]->lockChannelGroup();
            }
        }
        system_->flushCommands();
    }

    int bypassed_now = 0;
    for (int i = 0; i < actual_count; ++i)
    {
        if (buses[i] == nullptr) continue;
        FMOD::ChannelGroup* cg = nullptr;
        if (buses[i]->getChannelGroup(&cg) != FMOD_OK || cg == nullptr) continue;

        int num_dsps = 0;
        if (cg->getNumDSPs(&num_dsps) != FMOD_OK || num_dsps <= 0) continue;

        for (int d = 0; d < num_dsps; ++d)
        {
            FMOD::DSP* dsp = nullptr;
            if (cg->getDSP(d, &dsp) != FMOD_OK || dsp == nullptr) continue;
            // Never touch our own software EQ, Cabin Muffle, or Pan DSPs
            if (dsp == dsp_three_eq_ || dsp == dsp_cabin_muffle_ || dsp == dsp_pan_) continue;

            FMOD_DSP_TYPE type = FMOD_DSP_TYPE_UNKNOWN;
            if (dsp->getType(&type) != FMOD_OK) continue;

            const bool is_unconfigured_master_fx =
                type == FMOD_DSP_TYPE_SFXREVERB ||
                type == FMOD_DSP_TYPE_CONVOLUTIONREVERB ||
                type == FMOD_DSP_TYPE_ECHO ||
                type == FMOD_DSP_TYPE_ITECHO ||
                type == FMOD_DSP_TYPE_DELAY ||
                type == FMOD_DSP_TYPE_THREE_EQ ||
                type == FMOD_DSP_TYPE_MULTIBAND_EQ ||
                type == FMOD_DSP_TYPE_PARAMEQ ||
                type == FMOD_DSP_TYPE_LOWPASS ||
                type == FMOD_DSP_TYPE_LOWPASS_SIMPLE ||
                type == FMOD_DSP_TYPE_HIGHPASS ||
                type == FMOD_DSP_TYPE_HIGHPASS_SIMPLE;

            if (!is_unconfigured_master_fx) continue;

            bool already_bypassed = false;
            dsp->getBypass(&already_bypassed);
            if (!already_bypassed)
            {
                dsp->setBypass(true);
                ++bypassed_now;
            }
        }
    }

    if (bypassed_now > 0)
    {
        std::string msg = "[TS-Sound-Studio] Bypassed " + std::to_string(bypassed_now) +
                          " uninitialized master.bank cabin reverb/EQ DSP(s) for clean natural sound";
        scs_log_(SCS_LOG_TYPE_message, msg.c_str());
    }
}

void fmod_manager::apply_3d_source_positions()
{
    // Place truck sound sources around the driver (close enough to stay inside minDistance,
    // so volume stays full while head/camera rotation produces crisp directional stereo perspective!)
    auto pos_slot = [&](const std::string& slot, float x, float y, float z) {
        if (auto* ev = get_slot_event(slot))
        {
            ev->set_3d_attributes(x, y, z);
        }
    };
    pos_slot("engine", 0.0f, -0.35f, 1.35f);
    pos_slot("start_bad", 0.0f, -0.35f, 1.35f);
    pos_slot("turbo", 0.35f, -0.25f, 1.25f);
    pos_slot("exhaust", -0.70f, -0.20f, -1.35f);
    pos_slot("air_brake", 0.0f, -0.40f, 0.90f);
    pos_slot("park_brake", 0.15f, -0.20f, 0.60f);
    pos_slot("horn", 0.0f, 0.90f, 0.40f);
    pos_slot("air_horn", 0.0f, 0.95f, 0.30f);
    update_3d_listener();
}

void fmod_manager::update_3d_listener()
{
    if (system_ == nullptr) return;

    FMOD_3D_ATTRIBUTES listener{};
    listener.velocity = {0.0f, 0.0f, 0.0f};

    // Position listener slightly according to active camera perspective
    if (camera_mode_ == 2) // Chase rear (behind exhaust)
    {
        listener.position = {0.0f, 0.35f, -2.2f};
    }
    else if (camera_mode_ == 6) // Front bumper (right in front of engine & turbo)
    {
        listener.position = {0.0f, -0.25f, 2.0f};
    }
    else if (camera_mode_ == 5) // Lean out driver's left window
    {
        listener.position = {-0.85f, 0.0f, 0.15f};
    }
    else if (camera_mode_ == 4) // Roof
    {
        listener.position = {0.0f, 1.15f, 0.10f};
    }
    else if (camera_mode_ == 7) // Side wheel
    {
        listener.position = {-1.10f, -0.55f, 0.70f};
    }
    else
    {
        listener.position = {0.0f, 0.0f, 0.0f};
    }

    // Rotate forward/up by live SCS head_offset orientation (SCS heading is CCW from top: +yaw = look left = -X in FMOD)
    const float cy = std::cos(head_yaw_rad_);
    const float sy = std::sin(head_yaw_rad_);
    const float cp = std::cos(head_pitch_rad_);
    const float sp = std::sin(head_pitch_rad_);

    listener.forward = {-sy * cp, sp, cy * cp};
    listener.up = {sy * sp, cp, -cy * sp};
    system_->setListenerAttributes(0, &listener);
}

void fmod_manager::update_dsp_parameters()
{
    if (config == nullptr) return;

    const auto& d = config->dsp;
    const float openness = std::clamp(smooth_openness_, 0.0f, 1.0f);

    // 1. Optional Master Bass Boost EQ (12dB/oct; works whenever bass_gain_db != 0, 100% bypassed when 0.0 dB)
    if (dsp_three_eq_ != nullptr)
    {
        const float low_gain = std::clamp(d.bass_gain_db, -12.0f, 12.0f);
        const bool is_flat = (std::fabs(low_gain) < 0.05f);

        dsp_three_eq_->setBypass(is_flat);
        if (!is_flat)
        {
            dsp_three_eq_->setParameterFloat(FMOD_DSP_THREE_EQ_LOWGAIN, low_gain);
            dsp_three_eq_->setParameterFloat(FMOD_DSP_THREE_EQ_MIDGAIN, 0.0f);
            dsp_three_eq_->setParameterFloat(FMOD_DSP_THREE_EQ_HIGHGAIN, 0.0f);
            dsp_three_eq_->setParameterFloat(FMOD_DSP_THREE_EQ_LOWCROSSOVER, std::clamp(d.low_crossover_hz, 60.0f, 400.0f));
        }
    }

    // 2. Warm Butterworth 12dB/oct Low-Pass (Q=0.707, ZERO resonance, ZERO High-Pass!)
    //    + 105 Hz Low-Shelf so deep V8/turbo bass below 180 Hz stays velvety and dense inside closed cabin.
    if (dsp_cabin_muffle_ != nullptr)
    {
        const bool acoustics_active = (d.enabled || d.camera_tracking);
        fmod_hook::set_override_game_params(acoustics_active);
        const bool outside_now = camera_outside_ || head_outside_cabin_;
        const float f_closed_raw = std::clamp(d.cabin_muffle_hz, 300.0f, 6000.0f);
        const float f_open = outside_now
                                 ? 22000.0f
                                 : std::clamp(d.open_window_hz, std::max(f_closed_raw + 500.0f, 8000.0f), 22000.0f);
        const float strength = std::clamp(d.muffle_strength, 0.0f, 1.0f);

        // Effective closed cutoff scales smoothly with muffle_strength (at strength=1.0 -> exact f_closed_raw)
        const float f_closed = std::clamp(f_open * std::pow(f_closed_raw / f_open, strength), 300.0f, f_open);

        // Exact logarithmic interpolation with power 0.6:
        //   cutoff = freq_closed * pow(freq_open / freq_closed, pow(open_factor, 0.6))
        // Opens the high spectrum naturally on the very first 15-20% of window roll-down!
        const float curve = std::pow(openness, 0.6f);
        const float cutoff_hz = std::clamp(f_closed * std::pow(f_open / f_closed, curve), f_closed, f_open);

        // Exact bypass rule: fully open / exterior / disabled -> setBypass(true) for 100% untouched 22 kHz audio
        const bool should_bypass = !acoustics_active || (strength <= 0.01f) || (openness >= 0.99f) || (cutoff_hz >= 21500.0f);

        lpf_bypassed_ = should_bypass;
        current_cutoff_hz_ = should_bypass ? 22000.0f : cutoff_hz;

        dsp_cabin_muffle_->setBypass(should_bypass);
        if (!should_bypass)
        {
            // Band A: Pure Butterworth 12dB/oct LPF (Q=0.707 -> zero resonant ringing)
            dsp_cabin_muffle_->setParameterFloat(FMOD_DSP_MULTIBAND_EQ_A_Q, 0.707f);
            dsp_cabin_muffle_->setParameterFloat(FMOD_DSP_MULTIBAND_EQ_A_FREQUENCY, cutoff_hz);

            // Band B: Warm 105 Hz Low-Shelf preserving sub-180 Hz rumble when cabin exterior volume is lowered (-4..-6 dB)
            const float closed_gain = std::clamp(1.0f - (1.0f - config->volumes.environment) * strength, 0.15f, 1.0f);
            const float atten_db = std::max(0.0f, -20.0f * std::log10(closed_gain));
            const float low_shelf_db = std::clamp(atten_db * 0.65f, 0.0f, 4.5f) * (1.0f - openness) * strength;
            dsp_cabin_muffle_->setParameterFloat(FMOD_DSP_MULTIBAND_EQ_B_FREQUENCY, 105.0f);
            dsp_cabin_muffle_->setParameterFloat(FMOD_DSP_MULTIBAND_EQ_B_Q, 0.707f);
            dsp_cabin_muffle_->setParameterFloat(FMOD_DSP_MULTIBAND_EQ_B_GAIN, low_shelf_db);
        }
    }

    // 3. Subtle Directional Stereo Pan (open left/right window + head turn + lean-out)
    if (dsp_pan_ != nullptr)
    {
        const bool pan_active = (d.enabled || d.camera_tracking) && (std::fabs(smooth_pan_) > 0.01f);
        dsp_pan_->setBypass(!pan_active);
        if (pan_active)
        {
            dsp_pan_->setParameterFloat(FMOD_DSP_PAN_2D_STEREO_POSITION, std::clamp(smooth_pan_ * 100.0f, -45.0f, 45.0f));
        }
    }
}

void fmod_manager::poll_live_control_shm()
{
    if (config == nullptr) return;
    shared_control_t ctrl{};
    if (!shared_control_.poll(ctrl)) return;

    config->dsp.enabled = (ctrl.dsp_enabled != 0u);
    config->dsp.camera_tracking = (ctrl.camera_tracking != 0u);
    if (std::isfinite(ctrl.cabin_muffle_hz))
        config->dsp.cabin_muffle_hz = std::clamp(ctrl.cabin_muffle_hz, 300.0f, 6000.0f);
    if (std::isfinite(ctrl.open_window_hz))
        config->dsp.open_window_hz = std::clamp(ctrl.open_window_hz, 6000.0f, 22000.0f);
    if (std::isfinite(ctrl.muffle_strength))
        config->dsp.muffle_strength = std::clamp(ctrl.muffle_strength, 0.0f, 1.0f);
    if (std::isfinite(ctrl.bass_gain_db))
        config->dsp.bass_gain_db = std::clamp(ctrl.bass_gain_db, -12.0f, 12.0f);
    if (std::isfinite(ctrl.low_crossover_hz))
        config->dsp.low_crossover_hz = std::clamp(ctrl.low_crossover_hz, 60.0f, 400.0f);

    if (std::isfinite(ctrl.vol_environment))
        config->volumes.environment = std::clamp(ctrl.vol_environment, 0.0f, 2.0f);
    if (std::isfinite(ctrl.vol_master))
        config->volumes.master = std::clamp(ctrl.vol_master, 0.0f, 2.0f);
    if (std::isfinite(ctrl.vol_engine))
        config->volumes.engine = std::clamp(ctrl.vol_engine, 0.0f, 2.0f);
    if (std::isfinite(ctrl.vol_exhaust))
        config->volumes.exhaust = std::clamp(ctrl.vol_exhaust, 0.0f, 2.0f);
    if (std::isfinite(ctrl.vol_turbo))
        config->volumes.turbo = std::clamp(ctrl.vol_turbo, 0.0f, 2.0f);
    if (std::isfinite(ctrl.vol_brakes))
        config->volumes.brakes = std::clamp(ctrl.vol_brakes, 0.0f, 2.0f);
    if (std::isfinite(ctrl.vol_interior))
        config->volumes.interior = std::clamp(ctrl.vol_interior, 0.0f, 2.0f);
    if (std::isfinite(ctrl.vol_warnings))
        config->volumes.warnings = std::clamp(ctrl.vol_warnings, 0.0f, 2.0f);
    if (std::isfinite(ctrl.vol_navigation))
        config->volumes.navigation = std::clamp(ctrl.vol_navigation, 0.0f, 2.0f);

    status_dirty_ = true;
}

void fmod_manager::update_acoustics(const float dt)
{
    if (config == nullptr) return;

    // Exact open_factor directly from ETS2/ATS game memory + lean-out:
    //   open_factor = max(cabin_out, max(wnd_left, wnd_right)) in [0.0..1.0]
    //   If exterior camera or head leaning outside cab -> cabin_out_eff = 1.0
    const float cabin_out_eff = (camera_outside_ || head_outside_cabin_) ? 1.0f : std::clamp(mem_cabin_out_, 0.0f, 1.0f);
    const float window_max = std::max(std::clamp(wnd_left_, 0.0f, 1.0f), std::clamp(wnd_right_, 0.0f, 1.0f));
    current_window_open_ = window_max;
    effective_open_ = std::clamp(std::max(cabin_out_eff, window_max), 0.0f, 1.0f);

    // Smooth ~150ms exponential lerp (tau = 0.05s -> click-free transitions)
    const float clamped_dt = std::clamp(dt, 0.001f, 0.1f);
    const float alpha = 1.0f - std::exp(-clamped_dt / 0.05f);
    smooth_openness_ += (effective_open_ - smooth_openness_) * alpha;
    if (std::fabs(effective_open_ - smooth_openness_) < 0.0005f)
    {
        smooth_openness_ = effective_open_;
    }

    // Keep interior switches/blinkers crisp inside cabin; attenuate smoothly when camera is outside
    const float target_int = camera_outside_ ? 0.15f : (head_outside_cabin_ ? 0.55f : 1.0f);
    smooth_interior_gain_ += (target_int - smooth_interior_gain_) * alpha;
    if (std::fabs(target_int - smooth_interior_gain_) < 0.001f)
    {
        smooth_interior_gain_ = target_int;
    }

    // Subtle directional stereo pan (open left/right window, lean-out, or head turn inside cab)
    float target_pan = 0.0f;
    if (head_outside_cabin_)
    {
        target_pan = (head_offset_x_ < 0.0f) ? 0.16f : -0.16f;
    }
    else if (!camera_outside_)
    {
        const float win_diff = (wnd_right_ - wnd_left_) * 0.24f;
        const float head_pan = std::clamp(std::sin(head_yaw_rad_) * 0.22f, -0.25f, 0.25f);
        target_pan = std::clamp(win_diff + head_pan, -0.35f, 0.35f);
    }
    smooth_pan_ += (target_pan - smooth_pan_) * alpha;

    // Apply DSP parameters & bus volumes on EVERY telemetry frame so live UI sliders & window moves respond with zero lag!
    update_dsp_parameters();
    apply_category_volumes();
    publish_shared_acoustics(true);
}

void fmod_manager::publish_shared_acoustics(const bool connected)
{
    shared_acoustics_t data{};
    data.connected = connected ? 1u : 0u;
    data.window_left = wnd_left_;
    data.window_right = wnd_right_;
    data.cabin_out = head_outside_cabin_ ? 1.0f : mem_cabin_out_;
    data.effective_open = effective_open_;
    data.smooth_openness = smooth_openness_;
    data.cutoff_hz = current_cutoff_hz_;
    data.head_offset_x = head_offset_x_;
    data.is_outside = is_outside() ? 1u : 0u;
    data.head_outside = head_outside_cabin_ ? 1u : 0u;
    data.lpf_bypassed = lpf_bypassed_ ? 1u : 0u;
    data.source_mode = acoustics_source_mode_;
    data.camera_mode = head_outside_cabin_
                           ? 5u
                           : (camera_outside_ ? 2u : 1u);
    shared_acoustics_.write(data);
}

bool fmod_manager::init()
{
    const HRESULT co_res = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    if (co_res != S_OK && co_res != S_FALSE && co_res != RPC_E_CHANGED_MODE)
    {
        scs_log_(SCS_LOG_TYPE_error, "[TS-Sound-Studio] CoInitializeEx failed");
        return false;
    }

    shared_acoustics_.open();

    plugin_files_dir_ = fs::current_path() / "plugins" / "ts-fmod-plugin";
    std::error_code ec;
    fs::create_directories(plugin_files_dir_, ec);

    FMOD_RESULT res = FMOD::Studio::System::create(&system_);
    if (res != FMOD_OK)
    {
        scs_log_(SCS_LOG_TYPE_error, (std::string("[TS-Sound-Studio] Could not create FMOD system: ") + FMOD_ErrorString(res)).c_str());
        return false;
    }

    // Register our own FMOD Studio System pointer BEFORE enabling hooks so our calls pass straight through
    fmod_hook::set_plugin_system(system_);

    res = system_->initialize(128, FMOD_STUDIO_INIT_NORMAL, FMOD_INIT_NORMAL, nullptr);
    if (res != FMOD_OK)
    {
        scs_log_(SCS_LOG_TYPE_error, (std::string("[TS-Sound-Studio] Could not initialize FMOD: ") + FMOD_ErrorString(res)).c_str());
        return false;
    }

    res = system_->getCoreSystem(&core_system_);
    if (res != FMOD_OK || core_system_ == nullptr)
    {
        scs_log_(SCS_LOG_TYPE_error, (std::string("[TS-Sound-Studio] Could not get FMOD core system: ") + FMOD_ErrorString(res)).c_str());
        return false;
    }

    config = std::make_unique<::config>(scs_log_, plugin_files_dir_);
    config->load_config();
    runtime_muted_ = config->plugin_muted;
    runtime_dimmed_ = config->plugin_dimmed;

    // Install patch-independent MinHook detours on fmodstudio.dll (captures real wnd_left, wnd_right, cabin_out)
    fmod_hook::set_override_game_params(config->dsp.enabled || config->dsp.camera_tracking);
    fmod_hook::install(scs_log_);

    refresh_audio_drivers();
    apply_audio_device();
    setup_dsp_chain();

    // Load master.bank (required by FMOD Studio bus hierarchy)
    const fs::path master_bank_path = plugin_files_dir_ / "master.bank";
    if (fs::exists(master_bank_path))
    {
        res = system_->loadBankFile(master_bank_path.u8string().c_str(), FMOD_STUDIO_LOAD_BANK_NORMAL, &master_bank_);
        if (res != FMOD_OK)
        {
            scs_log_(SCS_LOG_TYPE_error, (std::string("[TS-Sound-Studio] Failed to load master.bank: ") + FMOD_ErrorString(res)).c_str());
            return false;
        }
        register_standard_scs_buses();
        sanitize_master_bank_dsps(true);
        attach_cabin_muffle_dsp();
    }
    else
    {
        attach_cabin_muffle_dsp();
        scs_log_(SCS_LOG_TYPE_warning, "[TS-Sound-Studio] master.bank not found in plugins/ts-fmod-plugin — waiting for manager setup");
    }

    reload_banks_for_current_truck();
    update_stock_bus_muting();
    capture_file_mtimes();
    last_reload_check_ = std::chrono::steady_clock::now();
    last_status_write_ = last_reload_check_;
    // SCS Telemetry SDK starts in the Main Menu (paused state) until SCS_TELEMETRY_EVENT_started fires.
    apply_pause_silence_locked(true);
    publish_shared_acoustics(true);
    write_runtime_status(true);
    start_pause_watchdog();

    return true;
}

std::vector<std::string> fmod_manager::read_selected_banks_txt() const
{
    std::vector<std::string> result;
    const fs::path selected_path = plugin_files_dir_ / "selected.bank.txt";
    if (!fs::exists(selected_path)) return result;

    std::ifstream in(selected_path);
    std::string line;
    while (std::getline(in, line))
    {
        line = common::trim(line);
        if (line.empty() || line[0] == '#') continue;
        // Strip trailing .bank if user wrote it
        if (line.size() > 5 && common::to_lower(line.substr(line.size() - 5)) == ".bank")
        {
            line = line.substr(0, line.size() - 5);
        }
        result.push_back(line);
    }
    return result;
}

std::vector<std::string> fmod_manager::resolve_banks_for_truck(std::string& out_profile_key) const
{
    if (config != nullptr)
    {
        // 1. Exact truck_id profile (e.g. "daf.xf", "scania.s_2016", "volvo.fh16_2012")
        if (!current_truck_id_.empty())
        {
            const std::string tid = common::to_lower(current_truck_id_);
            const auto it = config->truck_profiles.find(tid);
            if (it != config->truck_profiles.end() && !it->second.empty())
            {
                out_profile_key = tid;
                return it->second;
            }
        }
        // 2. Brand ID fallback (e.g. "daf", "scania", "volvo")
        if (!current_truck_brand_id_.empty())
        {
            const std::string bid = common::to_lower(current_truck_brand_id_);
            const auto it = config->truck_profiles.find(bid);
            if (it != config->truck_profiles.end() && !it->second.empty())
            {
                out_profile_key = bid;
                return it->second;
            }
        }
        // 3. Global default_banks from config.json
        if (!config->default_banks.empty())
        {
            out_profile_key = "default";
            return config->default_banks;
        }
    }

    // 4. Backward-compatible selected.bank.txt
    out_profile_key = "default";
    return read_selected_banks_txt();
}

void fmod_manager::unload_mod_banks()
{
    for (auto& [name, ev] : fmod_events_map_)
    {
        ev.release();
    }
    fmod_events_map_.clear();
    logical_slot_map_.clear();
    fmod_busses_map_.clear();

    for (auto* bank : loaded_mod_banks_)
    {
        if (bank != nullptr)
        {
            bank->unload();
        }
    }
    loaded_mod_banks_.clear();
    loaded_bank_names_.clear();

    if (system_ != nullptr)
    {
        system_->flushCommands();
    }
}

void fmod_manager::load_guids_for_bank(const std::string& bank_name, FMOD::Studio::Bank* bank)
{
    const fs::path guids_path = plugin_files_dir_ / (bank_name + ".bank.guids");
    if (!fs::exists(guids_path))
    {
        std::string msg = "[TS-Sound-Studio] Missing .bank.guids file for bank '" + bank_name + "'";
        scs_log_(SCS_LOG_TYPE_warning, msg.c_str());
        return;
    }

    // Build exact set of event GUIDs physically contained inside THIS .bank file.
    // Many FMOD mod packs export one shared GUIDs.txt for both engine.bank and effects.bank;
    // filtering by bank->getEventList() ensures an effects bank never overwrites or conflicts with engine events!
    std::unordered_set<std::string> bank_owned_guids;
    if (bank != nullptr)
    {
        int ev_count = 0;
        if (bank->getEventCount(&ev_count) == FMOD_OK && ev_count > 0)
        {
            std::vector<FMOD::Studio::EventDescription*> descs(static_cast<size_t>(ev_count), nullptr);
            int actual = 0;
            if (bank->getEventList(descs.data(), ev_count, &actual) == FMOD_OK)
            {
                for (int i = 0; i < actual; ++i)
                {
                    FMOD_GUID id{};
                    if (descs[i] != nullptr && descs[i]->getID(&id) == FMOD_OK)
                    {
                        bank_owned_guids.emplace(reinterpret_cast<const char*>(&id), sizeof(FMOD_GUID));
                    }
                }
            }
        }
    }

    std::ifstream file(guids_path);
    if (!file.is_open()) return;

    std::unordered_map<std::string, std::string> bank_events;
    std::string line;
    while (std::getline(file, line))
    {
        // Strip UTF-8 BOM if present
        if (line.size() >= 3 &&
            static_cast<unsigned char>(line[0]) == 0xEF &&
            static_cast<unsigned char>(line[1]) == 0xBB &&
            static_cast<unsigned char>(line[2]) == 0xBF)
        {
            line = line.substr(3);
        }
        line = common::trim(line);
        if (line.empty()) continue;

        const auto ws_pos = line.find_first_of(" \t");
        if (ws_pos == std::string::npos) continue;

        const std::string s_guid = common::trim(line.substr(0, ws_pos));
        const std::string channel_path = common::trim(line.substr(ws_pos + 1));

        if (channel_path.rfind("event:/", 0) == 0)
        {
            if (!bank_owned_guids.empty())
            {
                const FMOD_GUID parsed_guid = common::get_guid(s_guid);
                const std::string key(reinterpret_cast<const char*>(&parsed_guid), sizeof(FMOD_GUID));
                if (bank_owned_guids.find(key) == bank_owned_guids.end())
                {
                    continue;
                }
            }

            const std::string ev_name = channel_path.substr(7);
            const std::string lower_ev = common::to_lower(ev_name);
            // Never load AI/multiplayer remote/* events into player sound slots
            if (common::is_remote_event(lower_ev))
            {
                continue;
            }
            bank_events[ev_name] = s_guid;

            // Later banks take priority over earlier banks for duplicate event paths
            auto existing = fmod_events_map_.find(ev_name);
            if (existing != fmod_events_map_.end())
            {
                existing->second.release();
                fmod_events_map_.erase(existing);
            }

            fmod_event ev(system_, s_guid);
            if (ev.create_event_instance() == FMOD_OK)
            {
                fmod_events_map_.emplace(ev_name, ev);
            }
            else
            {
                std::string msg = "[TS-Sound-Studio] Could not create instance for event '" + ev_name + "'";
                scs_log_(SCS_LOG_TYPE_warning, msg.c_str());
            }
        }
        else if (channel_path.rfind("bus:/", 0) == 0)
        {
            const std::string bus_name = channel_path.substr(5);
            if (fmod_busses_map_.find(bus_name) == fmod_busses_map_.end())
            {
                FMOD_GUID guid = common::get_guid(s_guid);
                FMOD::Studio::Bus* bus = nullptr;
                if (system_->getBusByID(&guid, &bus) == FMOD_OK && bus != nullptr)
                {
                    fmod_busses_map_[bus_name] = bus;
                }
            }
        }
    }

    resolve_slot_for_bank(bank_name, bank_events);
}

void fmod_manager::resolve_slot_for_bank(const std::string& bank_name,
                                         const std::unordered_map<std::string, std::string>& bank_events)
{
    const bool effects_only = is_effects_only_bank_name(bank_name);
    auto is_engine_slot = [](const std::string& slot) {
        return slot == "engine" || slot == "exhaust" || slot == "turbo" || slot == "start_bad";
    };

    // 1. Explicit custom event_mapping from config.json for this bank
    if (config != nullptr)
    {
        auto apply_map = [&](const std::unordered_map<std::string, std::string>& mapping) {
            for (const auto& [slot, target] : mapping)
            {
                if (effects_only && is_engine_slot(slot)) continue;
                std::string matched;
                if (match_event_target(target, bank_events, matched))
                {
                    logical_slot_map_[slot] = matched;
                    std::string msg = "[TS-Sound-Studio] Mapped slot '" + slot + "' -> '" + matched + "' (bank: " + bank_name + ")";
                    scs_log_(SCS_LOG_TYPE_message, msg.c_str());
                }
            }
        };

        const auto global_it = config->event_mapping.find("*");
        if (global_it != config->event_mapping.end())
        {
            apply_map(global_it->second);
        }

        const auto bank_it = config->event_mapping.find(bank_name);
        if (bank_it != config->event_mapping.end())
        {
            apply_map(bank_it->second);
        }
    }

    // 2. Standard SCS / Slav Jerry / Kriechbaum event names (only if not explicitly overridden)
    const bool has_explicit_bank_map = (config != nullptr && config->event_mapping.count(bank_name) > 0);
    for (const auto& [slot, candidates] : get_default_slot_candidates())
    {
        if (effects_only && is_engine_slot(slot)) continue;
        if (has_explicit_bank_map && config->event_mapping.at(bank_name).count(slot) > 0)
        {
            continue;
        }
        for (const auto& cand : candidates)
        {
            std::string matched;
            if (match_event_target(cand, bank_events, matched))
            {
                logical_slot_map_[slot] = matched;
                break;
            }
        }
    }

    // 3. Smart bank-name-aware heuristic fallback for non-standard packs (e.g. Max2712 engine_dc13 / engine_dc16)
    if (effects_only) return;

    const std::string lower_bank = common::to_lower(bank_name);
    std::string preferred_prefix;
    if (lower_bank.find("v8") != std::string::npos || lower_bank.find("dc16") != std::string::npos)
    {
        preferred_prefix = "dc16";
    }
    else if (lower_bank.find("dc13") != std::string::npos || lower_bank.find("410") != std::string::npos ||
             lower_bank.find("450") != std::string::npos || lower_bank.find("eu6") != std::string::npos)
    {
        preferred_prefix = "dc13";
    }

    for (const auto& [slot, tokens] : get_heuristic_slot_tokens())
    {
        if (has_explicit_bank_map && config->event_mapping.at(bank_name).count(slot) > 0)
        {
            continue;
        }
        // Only apply heuristic if this bank didn't already bind via standard names
        bool standard_found = false;
        const auto& std_cands = get_default_slot_candidates().at(slot);
        for (const auto& c : std_cands)
        {
            if (bank_events.count(c) > 0)
            {
                standard_found = true;
                break;
            }
        }
        if (standard_found) continue;

        std::string fallback_hit;
        std::string preferred_hit;
        for (const auto& [ev_path, _guid] : bank_events)
        {
            const std::string lower_ev = common::to_lower(ev_path);
            if (common::is_remote_event(lower_ev)) continue;

            // Avoid mapping "exhaust" / "turbo" / "start_bad" into "engine" slot
            if (slot == "engine" && (lower_ev.find("exhaust") != std::string::npos ||
                                     lower_ev.find("turbo") != std::string::npos ||
                                     lower_ev.find("start_bad") != std::string::npos))
            {
                continue;
            }

            bool hit = false;
            for (const auto& tok : tokens)
            {
                if (lower_ev.find(tok) != std::string::npos)
                {
                    hit = true;
                    break;
                }
            }
            if (hit)
            {
                if (!preferred_prefix.empty() && lower_ev.find(preferred_prefix) != std::string::npos)
                {
                    preferred_hit = ev_path;
                    break;
                }
                if (fallback_hit.empty())
                {
                    fallback_hit = ev_path;
                }
            }
        }

        const std::string chosen = !preferred_hit.empty() ? preferred_hit : fallback_hit;
        if (!chosen.empty())
        {
            logical_slot_map_[slot] = chosen;
            std::string msg = "[TS-Sound-Studio] Auto-detected non-standard slot '" + slot + "' -> '" + chosen + "' (bank: " + bank_name + ")";
            scs_log_(SCS_LOG_TYPE_message, msg.c_str());
        }
    }
}

bool fmod_manager::load_bank_list(const std::vector<std::string>& bank_names)
{
    if (system_ == nullptr) return false;

    // Auto-layer: load engine/full banks FIRST, then dedicated effects-only banks SECOND
    // so an Engine pack (e.g. scania_2016) + Effects pack (e.g. scania_ng_effects / 6series_effects)
    // ALWAYS work together seamlessly regardless of toggle order!
    std::vector<std::string> ordered;
    ordered.reserve(bank_names.size());
    for (const auto& b : bank_names)
    {
        if (!is_effects_only_bank_name(b)) ordered.push_back(b);
    }
    for (const auto& b : bank_names)
    {
        if (is_effects_only_bank_name(b)) ordered.push_back(b);
    }

    for (const auto& bank_name : ordered)
    {
        const fs::path bank_path = plugin_files_dir_ / (bank_name + ".bank");
        if (!fs::exists(bank_path))
        {
            std::string msg = "[TS-Sound-Studio] Bank file not found: " + bank_name + ".bank";
            scs_log_(SCS_LOG_TYPE_warning, msg.c_str());
            continue;
        }

        FMOD::Studio::Bank* bank = nullptr;
        const FMOD_RESULT res = system_->loadBankFile(bank_path.u8string().c_str(), FMOD_STUDIO_LOAD_BANK_NORMAL, &bank);
        if (res != FMOD_OK)
        {
            std::string msg = "[TS-Sound-Studio] Failed to load bank '" + bank_name + "': " + FMOD_ErrorString(res);
            scs_log_(SCS_LOG_TYPE_error, msg.c_str());
            continue;
        }

        bank->loadSampleData();
        loaded_mod_banks_.push_back(bank);
        loaded_bank_names_.push_back(bank_name);
        load_guids_for_bank(bank_name, bank);

        std::string msg = "[TS-Sound-Studio] Loaded bank: " + bank_name;
        scs_log_(SCS_LOG_TYPE_message, msg.c_str());
    }

    register_standard_scs_buses();
    sanitize_master_bank_dsps(true);
    attach_cabin_muffle_dsp();
    apply_3d_source_positions();

    // Lock our plugin's FMOD Studio global parameters (wnd_left=1.0, wnd_right=1.0, cabin_out=1.0)
    // so standard master.bank ALWAYS outputs full-spectrum raw bass without SCS's tin-can window filter.
    lock_raw_fmod_global_params();

    apply_category_volumes();
    update_dsp_parameters();
    update_stock_bus_muting();

    if (audio_hard_paused_.load(std::memory_order_acquire))
    {
        for (auto& [_, ev] : fmod_events_map_)
        {
            ev.set_paused(true);
        }
    }

    status_dirty_ = true;
    return true;
}

void fmod_manager::reload_banks_for_current_truck()
{
    std::string profile_key;
    const auto banks = resolve_banks_for_truck(profile_key);

    unload_mod_banks();
    active_profile_key_ = profile_key;
    load_bank_list(banks);

    // Only restart engine/exhaust/turbo seamlessly if engine is actually running AND game is not paused in a menu
    if (engine_running_active_ && !is_effectively_paused_locked())
    {
        set_slot_parameter("engine", "rpm", last_rpm_);
        set_slot_parameter("exhaust", "rpm", last_rpm_);
        set_slot_parameter("engine", "load", last_load_);
        set_slot_parameter("exhaust", "load", last_load_);
        set_slot_parameter("turbo", "turbo", last_turbo_);
        set_slot_parameter("engine", "play", 1.0f);
        set_slot_parameter("exhaust", "play", 1.0f);
        set_slot_parameter("turbo", "play", 1.0f);
        set_slot_state("engine", true);
        set_slot_state("exhaust", true);
        set_slot_state("turbo", true);
        sanitize_master_bank_dsps(false);
    }

    std::string msg = "[TS-Sound-Studio] Active audio profile: '" + active_profile_key_ +
                      "' (" + std::to_string(loaded_bank_names_.size()) + " bank(s) loaded)";
    scs_log_(SCS_LOG_TYPE_message, msg.c_str());
}

void fmod_manager::apply_category_volumes()
{
    if (config == nullptr) return;
    const auto& v = config->volumes;

    // Single-path exterior volume morph: quieter inside closed cabin (v.environment),
    // smoothly opening to full loud 1.0 when window opens or camera switches outside!
    const bool acoustics_active = (config->dsp.enabled || config->dsp.camera_tracking);
    const float openness = std::clamp(smooth_openness_, 0.0f, 1.0f);
    const float strength = std::clamp(config->dsp.muffle_strength, 0.0f, 1.0f);
    const float closed_gain = 1.0f - (1.0f - v.environment) * (config->dsp.enabled ? strength : 1.0f);

    const float eng_vol = v.engine;
    const float exh_vol = v.exhaust;
    const float trb_vol = v.turbo;
    const float fx_vol = v.brakes;

    // Apply volumes to dedicated Studio buses; only scale event instances when no dedicated bus exists
    const bool has_eng_bus = (set_bus_volume("outside/exterior/truck_engine", eng_vol) == FMOD_OK);
    const bool has_exh_bus = (set_bus_volume("outside/exterior/truck_exhaust", exh_vol) == FMOD_OK);
    const bool has_trb_bus = (set_bus_volume("outside/exterior/truck_turbo", trb_vol) == FMOD_OK);
    const bool has_fx_bus = (set_bus_volume("outside/exterior/truck_effects", fx_vol) == FMOD_OK);
    set_bus_volume("outside/exterior/truck_noise", v.environment);

    const float int_vol_scaled = v.interior * smooth_interior_gain_;
    const bool has_int_bus = (set_bus_volume("cabin/interior", int_vol_scaled) == FMOD_OK);
    set_bus_volume("game/navigation", v.navigation);
    const bool has_ui_bus = (set_bus_volume("game/ui", v.warnings) == FMOD_OK);

    const float ext_gain = acoustics_active
                               ? (closed_gain + (1.0f - closed_gain) * openness)
                               : 1.0f;

    // Apply exterior gain to outside/exterior (parent of truck_*) and keep bus:/outside at 1.0 to avoid double scaling
    if (set_bus_volume("outside/exterior", ext_gain) == FMOD_OK)
    {
        set_bus_volume("outside", 1.0f);
    }
    else
    {
        set_bus_volume("outside", ext_gain);
    }

    auto set_slot_vol = [&](const std::string& slot, float gain) {
        if (auto* ev = get_slot_event(slot))
        {
            ev->set_volume(gain);
        }
    };

    // Keep event instance gain at 1.0 when its Studio bus already handles volume (prevents double attenuation!)
    set_slot_vol("engine", has_eng_bus ? 1.0f : eng_vol * ext_gain);
    set_slot_vol("start_bad", has_eng_bus ? 1.0f : eng_vol * ext_gain);
    set_slot_vol("exhaust", has_exh_bus ? 1.0f : exh_vol * ext_gain);
    set_slot_vol("turbo", has_trb_bus ? 1.0f : trb_vol * ext_gain);

    const float fx_ev_vol = has_fx_bus ? 1.0f : fx_vol;
    set_slot_vol("air_brake", fx_ev_vol);
    set_slot_vol("air_cutoff", fx_ev_vol);
    set_slot_vol("air_gear", fx_ev_vol);
    set_slot_vol("lift_axle", fx_ev_vol);
    set_slot_vol("retarder", fx_ev_vol);
    set_slot_vol("horn", fx_ev_vol);
    set_slot_vol("air_horn", fx_ev_vol);
    set_slot_vol("park_brake", fx_ev_vol);
    set_slot_vol("park_brake_off", fx_ev_vol);
    set_slot_vol("stick_retarder", fx_ev_vol);

    const float int_ev_vol = has_int_bus ? 1.0f : int_vol_scaled;
    set_slot_vol("blinker_on", int_ev_vol);
    set_slot_vol("blinker_off", int_ev_vol);
    set_slot_vol("stick_blinker", int_ev_vol);
    set_slot_vol("stick_blinker_off", int_ev_vol);
    set_slot_vol("stick_high_beam", int_ev_vol);
    set_slot_vol("stick_lights", int_ev_vol);
    set_slot_vol("stick_wipers", int_ev_vol);
    set_slot_vol("stick_hazard_warning", int_ev_vol);
    set_slot_vol("stick_light_horn", int_ev_vol);
    set_slot_vol("window_move", int_ev_vol);
    set_slot_vol("window_click", int_ev_vol);
    set_slot_vol("keys_start", int_ev_vol);
    set_slot_vol("keys_stop", int_ev_vol);
    set_slot_vol("wipers_up", int_ev_vol);
    set_slot_vol("wipers_down", int_ev_vol);

    const float warn_ev_vol = has_ui_bus ? 1.0f : v.warnings;
    set_slot_vol("air_warning", warn_ev_vol);
    set_slot_vol("warning_generic", warn_ev_vol);
    set_slot_vol("reverse", warn_ev_vol);
}

void fmod_manager::update_stock_bus_muting()
{
    uint32_t mask = fmod_hook::STOCK_MUTE_NONE;

    if (!runtime_muted_ && !loaded_bank_names_.empty() && config != nullptr)
    {
        auto has_slot = [&](const char* slot) {
            return get_slot_event(slot) != nullptr;
        };

        const bool has_engine =
            has_slot("engine") || has_slot("exhaust") || has_slot("turbo") || has_slot("start_bad");
        const bool has_effects =
            has_slot("air_brake") || has_slot("air_cutoff") || has_slot("air_gear") ||
            has_slot("lift_axle") || has_slot("retarder") || has_slot("reverse") ||
            has_slot("horn") || has_slot("air_horn");
        const bool has_interior =
            has_slot("blinker_on") || has_slot("blinker_off") || has_slot("stick_blinker") ||
            has_slot("park_brake") || has_slot("keys_start") || has_slot("wipers_up") ||
            has_slot("stick_lights") || has_slot("stick_wipers");

        if (config->stock_replace.engine_group && has_engine)
        {
            mask |= fmod_hook::STOCK_MUTE_ENGINE | fmod_hook::STOCK_MUTE_EXHAUST | fmod_hook::STOCK_MUTE_TURBO;
        }
        if (config->stock_replace.interior)
        {
            if (has_effects) mask |= fmod_hook::STOCK_MUTE_EFFECTS;
            if (has_interior) mask |= fmod_hook::STOCK_MUTE_INTERIOR;
        }
        if (config->stock_replace.environment)
        {
            mask |= fmod_hook::STOCK_MUTE_ENV;
        }
        if (config->stock_replace.navigation)
        {
            mask |= fmod_hook::STOCK_MUTE_NAV;
        }
    }

    fmod_hook::set_stock_mute_mask(mask);
}

void fmod_manager::update_master_gain(const float dt)
{
    if (config == nullptr) return;
    if (audio_hard_paused_.load(std::memory_order_acquire))
    {
        set_bus_volume("", 0.0f);
        if (master_channel_group_ != nullptr)
        {
            master_channel_group_->setMute(true);
            master_channel_group_->setVolume(0.0f);
            master_channel_group_->setPaused(true);
        }
        return;
    }

    const bool should_fade_mute = is_effectively_paused_locked();
    const float target_focus_gain = should_fade_mute ? 0.0f : 1.0f;

    // Smooth ~180ms fade-in / fade-out
    constexpr float fade_rate = 5.5f;
    const float step = std::clamp(dt, 0.001f, 0.1f) * fade_rate;
    if (focus_fade_gain_ < target_focus_gain)
    {
        focus_fade_gain_ = std::min(target_focus_gain, focus_fade_gain_ + step);
    }
    else if (focus_fade_gain_ > target_focus_gain)
    {
        focus_fade_gain_ = std::max(target_focus_gain, focus_fade_gain_ - step);
    }

    float effective_master = config->volumes.master * focus_fade_gain_;

    if (runtime_muted_)
    {
        effective_master = 0.0f;
    }
    else if (runtime_dimmed_)
    {
        const float dim_factor = std::clamp(1.0f - (config->dim_percent / 100.0f), 0.05f, 1.0f);
        effective_master *= dim_factor;
    }

    set_bus_volume("", effective_master);
    if (master_channel_group_ != nullptr)
    {
        master_channel_group_->setMute(runtime_muted_);
        master_channel_group_->setVolume(runtime_muted_ ? 0.0f : 1.0f);
    }
}

int64_t fmod_manager::steady_now_ms()
{
    return std::chrono::duration_cast<std::chrono::milliseconds>(
               std::chrono::steady_clock::now().time_since_epoch())
        .count();
}

bool fmod_manager::is_process_window_focused()
{
    const HWND fg = GetForegroundWindow();
    if (fg == nullptr) return false;
    DWORD fg_pid = 0;
    GetWindowThreadProcessId(fg, &fg_pid);
    return fg_pid == GetCurrentProcessId();
}

bool fmod_manager::is_effectively_paused_locked() const
{
    const bool auto_mute = (config != nullptr) ? config->auto_mute_pause_alttab : true;
    // In-game pause/menu/СТО/Map/Garage ALWAYS silences audio; auto_mute_pause_alttab controls Alt+Tab focus loss.
    return game_paused_ || sim_time_paused_ || game_fmod_paused_ || (auto_mute && !window_focused_);
}

bool fmod_manager::is_effectively_paused() const
{
    std::lock_guard<std::recursive_mutex> lock(fmod_mutex_);
    return is_effectively_paused_locked();
}

void fmod_manager::apply_pause_silence_locked(const bool paused)
{
    if (audio_hard_paused_.load(std::memory_order_acquire) == paused) return;
    audio_hard_paused_.store(paused, std::memory_order_release);

    static const char* kPauseBuses[] = {
        "", "outside", "outside/exterior", "cabin", "cabin/interior"
    };

    if (paused)
    {
        focus_fade_gain_ = 0.0f;
        for (auto& [_, ev] : fmod_events_map_)
        {
            ev.set_paused(true);
        }
        set_bus_volume("", 0.0f);
        for (const char* b : kPauseBuses)
        {
            pause_bus(b, true);
        }
        if (master_channel_group_ != nullptr)
        {
            master_channel_group_->setMute(true);
            master_channel_group_->setVolume(0.0f);
            master_channel_group_->setPaused(true);
        }
    }
    else
    {
        // Resume paused events & buses with zero initial gain so update_master_gain() fades in click-free (~180ms)
        focus_fade_gain_ = 0.0f;
        for (const char* b : kPauseBuses)
        {
            pause_bus(b, false);
        }
        for (auto& [_, ev] : fmod_events_map_)
        {
            ev.set_paused(false);
        }
        if (master_channel_group_ != nullptr)
        {
            master_channel_group_->setPaused(false);
            master_channel_group_->setMute(runtime_muted_);
            master_channel_group_->setVolume(runtime_muted_ ? 0.0f : 1.0f);
        }
    }

    if (system_ != nullptr)
    {
        system_->flushCommands();
        system_->update();
    }
    if (core_system_ != nullptr)
    {
        core_system_->update();
    }
}

void fmod_manager::start_pause_watchdog()
{
    if (pause_watchdog_.joinable()) return;
    watchdog_stop_.store(false, std::memory_order_release);
    pause_watchdog_ = std::thread(&fmod_manager::watchdog_loop, this);
}

void fmod_manager::stop_pause_watchdog()
{
    watchdog_stop_.store(true, std::memory_order_release);
    if (pause_watchdog_.joinable())
    {
        pause_watchdog_.join();
    }
}

void fmod_manager::watchdog_loop()
{
    while (!watchdog_stop_.load(std::memory_order_acquire))
    {
        std::this_thread::sleep_for(std::chrono::milliseconds(40));
        if (watchdog_stop_.load(std::memory_order_acquire)) break;

        const int64_t last_ms = last_tick_ms_.load(std::memory_order_acquire);
        const bool tick_stalled = (last_ms > 0) && ((steady_now_ms() - last_ms) > 140);
        const bool unfocused = !is_process_window_focused();
        const auto hook_st = fmod_hook::read_state();

        std::lock_guard<std::recursive_mutex> lock(fmod_mutex_);
        game_fmod_paused_ = hook_st.game_audio_paused;
        const bool auto_mute = (config != nullptr) ? config->auto_mute_pause_alttab : true;
        const bool should_hard_pause =
            game_paused_ || sim_time_paused_ || game_fmod_paused_ || tick_stalled || (auto_mute && unfocused);

        if (should_hard_pause)
        {
            apply_pause_silence_locked(true);
        }
        else if (!tick_stalled && !is_effectively_paused_locked())
        {
            apply_pause_silence_locked(false);
        }
    }
}

void fmod_manager::set_game_paused(const bool paused)
{
    std::lock_guard<std::recursive_mutex> lock(fmod_mutex_);
    const bool changed = (game_paused_ != paused);
    game_paused_ = paused;
    if (changed)
    {
        status_dirty_ = true;
    }

    if (paused)
    {
        apply_pause_silence_locked(true);
    }
    else
    {
        sim_time_paused_ = false;
        last_tick_ms_.store(steady_now_ms(), std::memory_order_release);
        if (!is_effectively_paused_locked())
        {
            apply_pause_silence_locked(false);
        }
    }
}

void fmod_manager::set_sim_time_paused(const bool paused)
{
    std::lock_guard<std::recursive_mutex> lock(fmod_mutex_);
    if (sim_time_paused_ != paused)
    {
        sim_time_paused_ = paused;
        status_dirty_ = true;
    }
    if (paused)
    {
        apply_pause_silence_locked(true);
    }
    else if (!is_effectively_paused_locked())
    {
        apply_pause_silence_locked(false);
    }
}

void fmod_manager::set_window_focused(const bool focused)
{
    std::lock_guard<std::recursive_mutex> lock(fmod_mutex_);
    if (window_focused_ != focused)
    {
        window_focused_ = focused;
        status_dirty_ = true;
    }
    const bool auto_mute = (config != nullptr) ? config->auto_mute_pause_alttab : true;
    if (auto_mute && !focused)
    {
        apply_pause_silence_locked(true);
    }
}

void fmod_manager::toggle_mute()
{
    set_muted(!runtime_muted_);
}

void fmod_manager::toggle_dim()
{
    set_dimmed(!runtime_dimmed_);
}

void fmod_manager::set_muted(const bool muted)
{
    std::lock_guard<std::recursive_mutex> lock(fmod_mutex_);
    if (runtime_muted_ != muted)
    {
        runtime_muted_ = muted;
        update_stock_bus_muting();
        std::string msg = std::string("[TS-Sound-Studio] Global Mute: ") + (runtime_muted_ ? "ON (stock sounds restored)" : "OFF");
        scs_log_(SCS_LOG_TYPE_message, msg.c_str());
        status_dirty_ = true;
    }
}

void fmod_manager::set_dimmed(const bool dimmed)
{
    if (runtime_dimmed_ != dimmed)
    {
        runtime_dimmed_ = dimmed;
        std::string msg = std::string("[TS-Sound-Studio] Quiet Mode (Dim): ") + (runtime_dimmed_ ? "ON" : "OFF");
        scs_log_(SCS_LOG_TYPE_message, msg.c_str());
        status_dirty_ = true;
    }
}

void fmod_manager::apply_hook_acoustics_state(const fmod_hook::intercepted_state_t& state)
{
    fmod_hook_hits_ = state.hit_count;
    muted_stock_mask_ = state.muted_stock_mask;

    if (game_fmod_paused_ != state.game_audio_paused)
    {
        game_fmod_paused_ = state.game_audio_paused;
        status_dirty_ = true;
        if (game_fmod_paused_)
        {
            apply_pause_silence_locked(true);
        }
    }

    if (!state.active) return;

    const float wl = std::clamp(state.wnd_left, 0.0f, 1.0f);
    const float wr = std::clamp(state.wnd_right, 0.0f, 1.0f);
    const float cab_out = std::clamp(state.cabin_out, 0.0f, 1.0f);
    const float win_pos = std::max(wl, wr);
    const bool ext_now = (cab_out > 0.5f);

    const bool changed =
        (acoustics_source_mode_ != 1u) ||
        !common::cmpf(wl, wnd_left_, 0.002f) ||
        !common::cmpf(wr, wnd_right_, 0.002f) ||
        !common::cmpf(cab_out, mem_cabin_out_, 0.002f) ||
        (camera_outside_ != ext_now);

    acoustics_source_mode_ = 1u;
    mem_source_ok_ = true;
    wnd_left_ = wl;
    wnd_right_ = wr;
    mem_cabin_out_ = cab_out;
    current_window_open_ = win_pos;
    camera_outside_ = ext_now;
    interior_camera_ = !ext_now;
    camera_mode_ = head_outside_cabin_ ? 5 : (ext_now ? 2 : 1);

    if (changed)
    {
        update_3d_listener();
        status_dirty_ = true;
    }
}

void fmod_manager::apply_game_acoustics_state(const scs_sound_state_t& state, const bool mem_valid)
{
    // If patch-independent FMOD Hook is already delivering live parameters, never let exe-memory fallback overwrite them
    if (acoustics_source_mode_ == 1u) return;

    mem_source_ok_ = mem_valid && state.valid;
    if (!mem_source_ok_) return;

    const float wl = std::clamp(state.window_left, 0.0f, 1.0f);
    const float wr = std::clamp(state.window_right, 0.0f, 1.0f);
    const float cab_out = std::clamp(state.cabin_out, 0.0f, 1.0f);
    const float win_pos = std::max(wl, wr);
    const bool ext_now = (!state.interior_camera) || (!state.is_camera_inside) || (cab_out > 0.5f);

    const bool changed =
        (acoustics_source_mode_ != 2u) ||
        !common::cmpf(wl, wnd_left_, 0.002f) ||
        !common::cmpf(wr, wnd_right_, 0.002f) ||
        !common::cmpf(cab_out, mem_cabin_out_, 0.002f) ||
        (camera_outside_ != ext_now) ||
        (interior_camera_ != state.interior_camera);

    acoustics_source_mode_ = 2u;
    wnd_left_ = wl;
    wnd_right_ = wr;
    mem_cabin_out_ = cab_out;
    current_window_open_ = win_pos;
    interior_camera_ = state.interior_camera;
    camera_outside_ = ext_now;
    camera_mode_ = (!state.interior_camera) ? 2 : (ext_now ? 5 : 1);

    if (changed)
    {
        update_3d_listener();
        status_dirty_ = true;
    }
}

void fmod_manager::set_head_default_position(const float x, const float y, const float z)
{
    head_default_x_ = x;
    head_default_y_ = y;
    head_default_z_ = z;
    has_head_default_pos_ = true;
}

void fmod_manager::set_head_state(const float off_x,
                                  const float off_y,
                                  const float off_z,
                                  const float yaw_rad,
                                  const float pitch_rad)
{
    head_offset_x_ = off_x;
    head_offset_y_ = off_y;
    head_offset_z_ = off_z;

    // Detect leaning head out of the cab window in Camera #1 (even if glass telemetry reads 0%):
    // Standard truck cab half-width is ~1.10-1.22 m; normal seat/TrackIR lateral range is < 0.30 m.
    const float cabin_x = has_head_default_pos_ ? (head_default_x_ + off_x) : off_x;
    bool next_head_out = head_outside_cabin_;
    if (!head_outside_cabin_)
    {
        if ((has_head_default_pos_ && std::fabs(cabin_x) > 1.08f) ||
            std::fabs(off_x) > 0.42f ||
            std::fabs(off_y) > 0.75f ||
            std::fabs(off_z) > 1.25f)
        {
            next_head_out = true;
        }
    }
    else
    {
        if ((!has_head_default_pos_ || std::fabs(cabin_x) < 1.02f) &&
            std::fabs(off_x) < 0.36f &&
            std::fabs(off_y) < 0.68f &&
            std::fabs(off_z) < 1.15f)
        {
            next_head_out = false;
        }
    }

    if (next_head_out != head_outside_cabin_)
    {
        head_outside_cabin_ = next_head_out;
        scs_log_(SCS_LOG_TYPE_message,
                 head_outside_cabin_
                     ? "[TS-Sound-Studio] Head lean-out detected (outside cabin boundary) -> unmuffling"
                     : "[TS-Sound-Studio] Head returned inside cabin");
        status_dirty_ = true;
    }

    if (!common::cmpf(head_yaw_rad_, yaw_rad, 0.005f) ||
        !common::cmpf(head_pitch_rad_, pitch_rad, 0.005f))
    {
        head_yaw_rad_ = yaw_rad;
        head_pitch_rad_ = pitch_rad;
        update_3d_listener();
    }
}

void fmod_manager::on_truck_changed(const std::string& truck_id,
                                    const std::string& brand_id,
                                    const std::string& brand,
                                    const std::string& name)
{
    const bool identity_changed = (truck_id != current_truck_id_ || brand_id != current_truck_brand_id_);
    current_truck_id_ = truck_id;
    current_truck_brand_id_ = brand_id;
    current_truck_brand_ = brand;
    current_truck_name_ = name;
    head_outside_cabin_ = false;
    status_dirty_ = true;

    if (!identity_changed) return;

    std::string msg = "[TS-Sound-Studio] Detected truck: " + brand + " " + name +
                      " (id='" + truck_id + "', brand_id='" + brand_id + "')";
    scs_log_(SCS_LOG_TYPE_message, msg.c_str());

    std::string next_profile;
    const auto next_banks = resolve_banks_for_truck(next_profile);
    if (next_banks != loaded_bank_names_ || next_profile != active_profile_key_)
    {
        reload_banks_for_current_truck();
    }
}

fmod_event* fmod_manager::get_slot_event(const std::string& slot_or_path)
{
    const auto slot_it = logical_slot_map_.find(slot_or_path);
    if (slot_it != logical_slot_map_.end())
    {
        const auto ev_it = fmod_events_map_.find(slot_it->second);
        if (ev_it != fmod_events_map_.end())
        {
            return &ev_it->second;
        }
    }

    const auto raw_it = fmod_events_map_.find(slot_or_path);
    if (raw_it != fmod_events_map_.end())
    {
        return &raw_it->second;
    }
    return nullptr;
}

FMOD::Studio::Bus* fmod_manager::get_bus(const char* name)
{
    const auto it = fmod_busses_map_.find(name);
    return (it == fmod_busses_map_.end()) ? nullptr : it->second;
}

FMOD_RESULT fmod_manager::set_global_parameter(const char* param_name, const float value) const
{
    if (system_ == nullptr) return FMOD_ERR_NOTREADY;
    return system_->setParameterByName(param_name, value);
}

FMOD_RESULT fmod_manager::set_slot_parameter(const std::string& slot_or_path, const char* param_name, const float value)
{
    auto* ev = get_slot_event(slot_or_path);
    if (ev == nullptr) return FMOD_ERR_EVENT_NOTFOUND;
    return ev->set_parameter_by_name(param_name, value);
}

FMOD_RESULT fmod_manager::set_slot_state(const std::string& slot_or_path, const bool state, const bool only_when_stopped)
{
    auto* ev = get_slot_event(slot_or_path);
    if (ev == nullptr) return FMOD_ERR_EVENT_NOTFOUND;

    FMOD_STUDIO_PLAYBACK_STATE playback_state = FMOD_STUDIO_PLAYBACK_STOPPED;
    ev->get_playback_state(&playback_state);
    if (playback_state != FMOD_STUDIO_PLAYBACK_STOPPED && only_when_stopped)
    {
        return FMOD_OK;
    }
    return state ? ev->start() : ev->stop(FMOD_STUDIO_STOP_ALLOWFADEOUT);
}

FMOD_RESULT fmod_manager::stop_slot_immediate(const std::string& slot_or_path)
{
    auto* ev = get_slot_event(slot_or_path);
    if (ev == nullptr) return FMOD_ERR_EVENT_NOTFOUND;
    return ev->stop(FMOD_STUDIO_STOP_IMMEDIATE);
}

bool fmod_manager::is_slot_playing(const std::string& slot_or_path)
{
    auto* ev = get_slot_event(slot_or_path);
    if (ev == nullptr) return false;
    FMOD_STUDIO_PLAYBACK_STATE st = FMOD_STUDIO_PLAYBACK_STOPPED;
    if (ev->get_playback_state(&st) != FMOD_OK) return false;
    return st != FMOD_STUDIO_PLAYBACK_STOPPED;
}

FMOD_RESULT fmod_manager::set_bus_volume(const char* bus_name, const float value)
{
    auto* bus = get_bus(bus_name);
    if (bus == nullptr) return FMOD_ERR_EVENT_NOTFOUND;
    return bus->setVolume(value);
}

FMOD_RESULT fmod_manager::pause_bus(const char* bus_name, const bool state)
{
    auto* bus = get_bus(bus_name);
    if (bus == nullptr) return FMOD_ERR_EVENT_NOTFOUND;
    return bus->setPaused(state);
}

void fmod_manager::capture_file_mtimes()
{
    std::error_code ec;
    const fs::path cfg = plugin_files_dir_ / "config.json";
    if (fs::exists(cfg, ec))
    {
        config_mtime_ = fs::last_write_time(cfg, ec);
        config_size_ = fs::file_size(cfg, ec);
        has_config_mtime_ = !ec;
    }
    const fs::path sel = plugin_files_dir_ / "selected.bank.txt";
    if (fs::exists(sel, ec))
    {
        selected_banks_mtime_ = fs::last_write_time(sel, ec);
        selected_size_ = fs::file_size(sel, ec);
        has_selected_mtime_ = !ec;
    }
    const fs::path trig = plugin_files_dir_ / "reload.trigger";
    if (fs::exists(trig, ec))
    {
        reload_trigger_mtime_ = fs::last_write_time(trig, ec);
        has_trigger_mtime_ = !ec;
    }
}

bool fmod_manager::has_files_changed()
{
    std::error_code ec;
    bool changed = false;

    const fs::path cfg = plugin_files_dir_ / "config.json";
    if (fs::exists(cfg, ec))
    {
        const auto t = fs::last_write_time(cfg, ec);
        const auto sz = fs::file_size(cfg, ec);
        if (!ec && (!has_config_mtime_ || t != config_mtime_ || sz != config_size_))
        {
            config_mtime_ = t;
            config_size_ = sz;
            has_config_mtime_ = true;
            changed = true;
        }
    }

    const fs::path sel = plugin_files_dir_ / "selected.bank.txt";
    if (fs::exists(sel, ec))
    {
        const auto t = fs::last_write_time(sel, ec);
        const auto sz = fs::file_size(sel, ec);
        if (!ec && (!has_selected_mtime_ || t != selected_banks_mtime_ || sz != selected_size_))
        {
            selected_banks_mtime_ = t;
            selected_size_ = sz;
            has_selected_mtime_ = true;
            changed = true;
        }
    }

    const fs::path trig = plugin_files_dir_ / "reload.trigger";
    if (fs::exists(trig, ec))
    {
        const auto t = fs::last_write_time(trig, ec);
        if (!ec && (!has_trigger_mtime_ || t != reload_trigger_mtime_))
        {
            reload_trigger_mtime_ = t;
            has_trigger_mtime_ = true;
            changed = true;
        }
    }

    return changed;
}

void fmod_manager::check_hot_reload()
{
    const auto now = std::chrono::steady_clock::now();
    // Fast 150ms live polling so slider/toggle edits in the desktop app apply almost instantaneously while ETS2 runs!
    if (std::chrono::duration_cast<std::chrono::milliseconds>(now - last_reload_check_).count() < 150)
    {
        return;
    }
    last_reload_check_ = now;

    if (!has_files_changed()) return;

    const auto prev_mapping = config->event_mapping;
    const bool prev_cfg_muted = config->plugin_muted;
    const bool prev_cfg_dimmed = config->plugin_dimmed;

    if (config->load_config())
    {
        // Only overwrite runtime mute/dim if config.json explicitly changed them (so in-game hotkeys persist)
        if (config->plugin_muted != prev_cfg_muted)
        {
            runtime_muted_ = config->plugin_muted;
        }
        if (config->plugin_dimmed != prev_cfg_dimmed)
        {
            runtime_dimmed_ = config->plugin_dimmed;
        }

        apply_audio_device();
        apply_category_volumes();
        update_dsp_parameters();
        update_stock_bus_muting();

        std::string next_profile;
        const auto next_banks = resolve_banks_for_truck(next_profile);
        const bool trigger_exists = fs::exists(plugin_files_dir_ / "reload.trigger");

        // Compare bank sets accounting for auto-layering order (engine banks first, effects banks second)
        std::vector<std::string> ordered_next;
        for (const auto& b : next_banks) if (!is_effects_only_bank_name(b)) ordered_next.push_back(b);
        for (const auto& b : next_banks) if (is_effects_only_bank_name(b)) ordered_next.push_back(b);

        if (ordered_next != loaded_bank_names_ || next_profile != active_profile_key_ ||
            config->event_mapping != prev_mapping || trigger_exists)
        {
            scs_log_(SCS_LOG_TYPE_message, "[TS-Sound-Studio] Hot-reloading sound banks...");
            reload_banks_for_current_truck();
            if (trigger_exists)
            {
                std::error_code ec;
                fs::remove(plugin_files_dir_ / "reload.trigger", ec);
                has_trigger_mtime_ = false;
            }
        }

        status_dirty_ = true;
    }
}

void fmod_manager::write_runtime_status(const bool connected)
{
    if (plugin_files_dir_.empty()) return;

    nlohmann::ordered_json j;
    j["connected"] = connected;
    j["plugin_version"] = common::plugin_version;
    j["game_id"] = game_id_;
    j["truck_id"] = current_truck_id_;
    j["truck_brand_id"] = current_truck_brand_id_;
    j["truck_brand"] = current_truck_brand_;
    j["truck_name"] = current_truck_name_;
    j["active_profile"] = active_profile_key_;
    j["loaded_banks"] = loaded_bank_names_;
    j["plugin_muted"] = runtime_muted_;
    j["plugin_dimmed"] = runtime_dimmed_;
    j["paused"] = is_effectively_paused_locked();
    j["window_focused"] = window_focused_;
    j["is_outside"] = is_outside();
    j["camera_outside"] = camera_outside_;
    j["head_outside"] = head_outside_cabin_;
    j["lpf_bypassed"] = lpf_bypassed_;
    j["mem_source_ok"] = mem_source_ok_;
    j["source_mode"] = acoustics_source_mode_;
    j["fmod_hook_hits"] = fmod_hook_hits_;
    j["stock_buses_muted"] = muted_stock_mask_;
    j["camera_mode"] = camera_mode_;
    j["muffle_cutoff_hz"] = current_cutoff_hz_;
    j["wnd_left"] = wnd_left_;
    j["wnd_right"] = wnd_right_;
    j["cabin_out"] = head_outside_cabin_ ? 1.0f : mem_cabin_out_;
    j["window_pos"] = current_window_open_;
    j["effective_open"] = effective_open_;
    j["smooth_openness"] = smooth_openness_;
    j["current_driver_index"] = current_driver_index_;

    nlohmann::ordered_json dev_arr = nlohmann::ordered_json::array();
    for (const auto& d : drivers_)
    {
        dev_arr.push_back({{"index", d.index}, {"name", d.name}});
    }
    j["output_devices"] = dev_arr;

    const auto now_sec = std::chrono::duration_cast<std::chrono::seconds>(
                             std::chrono::system_clock::now().time_since_epoch())
                             .count();
    j["timestamp"] = now_sec;

    const fs::path tmp_path = plugin_files_dir_ / "runtime_status.json.tmp";
    const fs::path final_path = plugin_files_dir_ / "runtime_status.json";

    std::ofstream out(tmp_path, std::ios::trunc);
    if (out.is_open())
    {
        out << j.dump(2);
        out.close();
        std::error_code ec;
        fs::rename(tmp_path, final_path, ec);
        if (ec)
        {
            fs::copy_file(tmp_path, final_path, fs::copy_options::overwrite_existing, ec);
            fs::remove(tmp_path, ec);
        }
    }
    status_dirty_ = false;
}

void fmod_manager::mark_engine_ran()
{
    std::lock_guard<std::recursive_mutex> lock(fmod_mutex_);
    engine_ran_since_reload_ = true;
}

void fmod_manager::maybe_auto_reload_on_engine_off()
{
    std::lock_guard<std::recursive_mutex> lock(fmod_mutex_);
    if (!engine_ran_since_reload_ || engine_running_active_ || is_effectively_paused_locked())
    {
        return;
    }
    if (loaded_bank_names_.empty())
    {
        engine_ran_since_reload_ = false;
        return;
    }

    const auto now = std::chrono::steady_clock::now();
    if (has_auto_reloaded_ &&
        std::chrono::duration_cast<std::chrono::seconds>(now - last_auto_reload_time_).count() < 5)
    {
        return;
    }

    engine_ran_since_reload_ = false;
    has_auto_reloaded_ = true;
    last_auto_reload_time_ = now;

    scs_log_(SCS_LOG_TYPE_message,
             "[TS-Sound-Studio] Engine shut off -> auto-reloading sound banks cleanly (anti-underwater refresh)");
    reload_banks_for_current_truck();
}

void fmod_manager::update_telemetry_cache(const float rpm, const float load, const float turbo)
{
    last_rpm_ = rpm;
    last_load_ = load;
    last_turbo_ = turbo;
}

void fmod_manager::tick_paused(const float dt)
{
    (void)dt;
    std::lock_guard<std::recursive_mutex> lock(fmod_mutex_);
    last_tick_ms_.store(steady_now_ms(), std::memory_order_release);

    // Strictly enforce hard pause & mute while in Menu / Escape / СТО / Map / Garage / Alt+Tab
    apply_pause_silence_locked(true);
    set_bus_volume("", 0.0f);
    if (master_channel_group_ != nullptr)
    {
        master_channel_group_->setMute(true);
        master_channel_group_->setVolume(0.0f);
        master_channel_group_->setPaused(true);
    }

    // Keep desktop manager live controls, hot-reload & status responsive without pumping audio!
    poll_live_control_shm();
    check_hot_reload();
    update_stock_bus_muting();

    const auto now = std::chrono::steady_clock::now();
    if (status_dirty_ ||
        std::chrono::duration_cast<std::chrono::milliseconds>(now - last_status_write_).count() >= 150)
    {
        last_status_write_ = now;
        write_runtime_status(true);
    }
}

void fmod_manager::tick(const float dt, const bool engine_running)
{
    std::lock_guard<std::recursive_mutex> lock(fmod_mutex_);
    last_tick_ms_.store(steady_now_ms(), std::memory_order_release);

    if (is_effectively_paused_locked())
    {
        tick_paused(dt);
        return;
    }

    if (audio_hard_paused_.load(std::memory_order_acquire))
    {
        apply_pause_silence_locked(false);
    }

    const bool engine_just_started = engine_running && !engine_running_active_;
    engine_running_active_ = engine_running;
    poll_live_control_shm();
    check_hot_reload();
    update_stock_bus_muting();
    lock_raw_fmod_global_params();
    update_master_gain(dt);
    update_acoustics(dt);

    if (system_ != nullptr)
    {
        system_->update();
    }

    if (engine_just_started)
    {
        sanitize_master_bank_dsps(true);
    }

    const auto now = std::chrono::steady_clock::now();
    if (status_dirty_ ||
        std::chrono::duration_cast<std::chrono::milliseconds>(now - last_status_write_).count() >= 150)
    {
        last_status_write_ = now;
        sanitize_master_bank_dsps(false);
        write_runtime_status(true);
    }
}
