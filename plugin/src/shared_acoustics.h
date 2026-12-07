#pragma once

// Lock-free Windows Shared Memory publisher for live C++ -> Python UI acoustics telemetry
// (window_pos, is_outside, head_outside, cutoff_hz, lpf_bypassed). Display-only in Python UI.

#include <cstdint>
#include <cstring>
#include <windows.h>

inline constexpr const char* kSharedAcousticsName = "Local\\TS_Sound_Studio_Acoustics_v1";
inline constexpr uint32_t kSharedAcousticsMagic = 0x54535331u; // 'TSS1'
inline constexpr uint32_t kSharedAcousticsVersion = 1u;

#pragma pack(push, 1)
struct shared_acoustics_t
{
    uint32_t magic;
    uint32_t version;
    uint32_t seq;
    uint32_t connected;
    float window_left;
    float window_right;
    float window_pos;
    float effective_open;
    float smooth_openness;
    float cutoff_hz;
    float head_offset_x;
    uint32_t is_outside;
    uint32_t head_outside;
    uint32_t lpf_bypassed;
    uint32_t mem_source_ok;
    uint32_t reserved;
};
#pragma pack(pop)

static_assert(sizeof(shared_acoustics_t) == 64, "shared_acoustics_t must be 64 bytes");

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
