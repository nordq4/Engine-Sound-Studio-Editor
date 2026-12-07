#pragma once

// Lock-free Windows Shared Memory bridge between C++ plugin and Python UI:
//   1. Local\TS_Sound_Studio_Acoustics_v1 (C++ -> Python, 64 bytes): live wnd_left, wnd_right, cabin_out, camera_mode, cutoff_hz
//   2. Local\TS_Sound_Studio_Control_v1   (Python -> C++, 80 bytes): zero-latency live DSP & volume sliders applied every telemetry frame

#include <cstdint>
#include <cstring>
#include <windows.h>

inline constexpr const char* kSharedAcousticsName = "Local\\TS_Sound_Studio_Acoustics_v1";
inline constexpr uint32_t kSharedAcousticsMagic = 0x54535331u; // 'TSS1'
inline constexpr uint32_t kSharedAcousticsVersion = 1u;

inline constexpr const char* kSharedControlName = "Local\\TS_Sound_Studio_Control_v1";
inline constexpr uint32_t kSharedControlMagic = 0x54534331u; // 'TSC1'
inline constexpr uint32_t kSharedControlVersion = 1u;

#pragma pack(push, 1)
struct shared_acoustics_t
{
    uint32_t magic;
    uint32_t version;
    uint32_t seq;
    uint32_t connected;
    float window_left;
    float window_right;
    float cabin_out;
    float effective_open;
    float smooth_openness;
    float cutoff_hz;
    float head_offset_x;
    uint32_t is_outside;
    uint32_t head_outside;
    uint32_t lpf_bypassed;
    uint32_t source_mode; // 1 = FMOD Hook (patch-independent), 2 = Memory fallback, 0 = HeadOffset only
    uint32_t camera_mode; // 1 = Cabin, 2 = Exterior, 5 = Lean-out
};

struct shared_control_t
{
    uint32_t magic;
    uint32_t version;
    uint32_t seq;
    uint32_t dsp_enabled;
    uint32_t camera_tracking;
    float cabin_muffle_hz;
    float open_window_hz;
    float muffle_strength;
    float bass_gain_db;
    float low_crossover_hz;
    float vol_environment;
    float vol_master;
    float vol_engine;
    float vol_exhaust;
    float vol_turbo;
    float vol_brakes;
    float vol_interior;
    float vol_warnings;
    float vol_navigation;
    uint32_t reserved;
};
#pragma pack(pop)

static_assert(sizeof(shared_acoustics_t) == 64, "shared_acoustics_t must be 64 bytes");
static_assert(sizeof(shared_control_t) == 80, "shared_control_t must be 80 bytes");

class shared_acoustics_writer
{
    HANDLE mapping_ = nullptr;
    shared_acoustics_t* view_ = nullptr;
    uint32_t seq_ = 0;

public:
    shared_acoustics_writer() = default;
    ~shared_acoustics_writer() { close(); }

    bool open()
    {
        if (view_ != nullptr) return true;
        mapping_ = CreateFileMappingA(
            INVALID_HANDLE_VALUE,
            nullptr,
            PAGE_READWRITE,
            0,
            static_cast<DWORD>(sizeof(shared_acoustics_t)),
            kSharedAcousticsName);
        if (mapping_ == nullptr) return false;

        view_ = static_cast<shared_acoustics_t*>(
            MapViewOfFile(mapping_, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(shared_acoustics_t)));
        if (view_ == nullptr)
        {
            CloseHandle(mapping_);
            mapping_ = nullptr;
            return false;
        }

        std::memset(view_, 0, sizeof(shared_acoustics_t));
        view_->magic = kSharedAcousticsMagic;
        view_->version = kSharedAcousticsVersion;
        return true;
    }

    void write(const shared_acoustics_t& data)
    {
        if (view_ == nullptr && !open()) return;
        shared_acoustics_t copy = data;
        copy.magic = kSharedAcousticsMagic;
        copy.version = kSharedAcousticsVersion;
        copy.seq = ++seq_;
        std::memcpy(view_, &copy, sizeof(shared_acoustics_t));
    }

    void close()
    {
        if (view_ != nullptr)
        {
            view_->connected = 0;
            view_->seq = ++seq_;
            UnmapViewOfFile(view_);
            view_ = nullptr;
        }
        if (mapping_ != nullptr)
        {
            CloseHandle(mapping_);
            mapping_ = nullptr;
        }
    }
};

class shared_control_reader
{
    HANDLE mapping_ = nullptr;
    const shared_control_t* view_ = nullptr;
    uint32_t last_seq_ = 0;
    uint32_t open_cooldown_ticks_ = 0;

public:
    shared_control_reader() = default;
    ~shared_control_reader() { close(); }

    bool try_open()
    {
        if (view_ != nullptr) return true;
        if (open_cooldown_ticks_ > 0)
        {
            --open_cooldown_ticks_;
            return false;
        }
        mapping_ = OpenFileMappingA(FILE_MAP_READ, FALSE, kSharedControlName);
        if (mapping_ == nullptr)
        {
            open_cooldown_ticks_ = 30; // retry ~twice/sec while UI is closed
            return false;
        }
        view_ = static_cast<const shared_control_t*>(
            MapViewOfFile(mapping_, FILE_MAP_READ, 0, 0, sizeof(shared_control_t)));
        if (view_ == nullptr)
        {
            CloseHandle(mapping_);
            mapping_ = nullptr;
            open_cooldown_ticks_ = 30;
            return false;
        }
        return true;
    }

    bool poll(shared_control_t& out)
    {
        if (!try_open()) return false;
        shared_control_t snap{};
        std::memcpy(&snap, view_, sizeof(shared_control_t));
        if (snap.magic != kSharedControlMagic || snap.version != kSharedControlVersion)
        {
            return false;
        }
        if (snap.seq == 0 || snap.seq == last_seq_)
        {
            return false;
        }
        last_seq_ = snap.seq;
        out = snap;
        return true;
    }

    void close()
    {
        if (view_ != nullptr)
        {
            UnmapViewOfFile(view_);
            view_ = nullptr;
        }
        if (mapping_ != nullptr)
        {
            CloseHandle(mapping_);
            mapping_ = nullptr;
        }
        last_seq_ = 0;
    }
};
