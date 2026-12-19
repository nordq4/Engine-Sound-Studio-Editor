#pragma once

// Safe read-only ETS2/ATS sound_library_t memory reader for window_pos & camera inside/outside state.
// Pattern & struct offsets derived from dariowouters/ts-fmod-plugin (MIT License).
// All memory reads are strictly read-only, VirtualQuery page-checked, and range-validated so the plugin
// NEVER crashes even on future ETS2/ATS updates (gracefully falls back to SCS Telemetry head_offset).

#include <cmath>
#include <cstdint>
#include <sstream>
#include <string>
#include <vector>
#include <windows.h>

struct scs_sound_state_t
{
    bool valid = false;
    bool interior_camera = true;   // true = Camera #1 interior view; false = exterior camera (2..8, 0)
    bool is_camera_inside = true;  // false when outside OR leaning head out window
    float cabin_out = 0.0f;        // 0.0 = inside cab, 1.0 = outside / leaning out
    float camera_rot_cabin = 0.0f; // cabin camera yaw
    float window_left = 0.0f;      // continuous [0.0..1.0]
    float window_right = 0.0f;     // continuous [0.0..1.0]
};

struct scs_actor_state_t
{
    bool valid = false;
    uint32_t engine_state = 0;   // 0 = off, 1 = cranking (starter), 2 = running, 3 = shutting down
    bool ignition = false;
    bool has_turbo = false;
    float turbo_pressure = 0.0f; // 0.0..1.0
};

class scs_game_memory
{
    uintptr_t game_base_ = 0;
    size_t image_size_ = 0;
    uintptr_t sound_system_ptr_ = 0;
    uintptr_t base_ctrl_ptr_ = 0;
    uint32_t game_actor_offset_ = 0;
    bool scanned_ = false;
    bool actor_scanned_ = false;

    static bool is_readable_memory(const uintptr_t addr, const size_t bytes)
    {
        if (addr < 0x10000 || bytes == 0) return false;
        MEMORY_BASIC_INFORMATION mbi{};
        if (VirtualQuery(reinterpret_cast<LPCVOID>(addr), &mbi, sizeof(mbi)) == 0) return false;
        if (mbi.State != MEM_COMMIT) return false;
        const DWORD prot = mbi.Protect & 0xFF;
        const bool readable = (prot == PAGE_READONLY || prot == PAGE_READWRITE ||
                               prot == PAGE_WRITECOPY || prot == PAGE_EXECUTE_READ ||
                               prot == PAGE_EXECUTE_READWRITE || prot == PAGE_EXECUTE_WRITECOPY);
        if (!readable || (mbi.Protect & (PAGE_GUARD | PAGE_NOACCESS)) != 0) return false;
        const uintptr_t region_end = reinterpret_cast<uintptr_t>(mbi.BaseAddress) + mbi.RegionSize;
        return (addr + bytes) <= region_end;
    }

    static uintptr_t scan_pattern_safe(const char* sig, const uintptr_t start, const size_t length)
    {
        struct pat_byte_t
        {
            bool wildcard = true;
            uint8_t val = 0;
        };
        std::vector<pat_byte_t> pat;
        std::istringstream iss(sig);
        std::string tok;
        while (iss >> tok)
        {
            if (tok[0] == '?')
            {
                pat.push_back({true, 0});
            }
            else if (tok.size() == 2)
            {
                unsigned int v = 0;
                std::istringstream hs(tok);
                if (hs >> std::hex >> v)
                {
                    pat.push_back({false, static_cast<uint8_t>(v)});
                }
                else
                {
                    return 0;
                }
            }
            else
            {
                return 0;
            }
        }
        if (pat.empty() || start == 0 || length < pat.size()) return 0;

        const uintptr_t end_addr = start + length;
        uintptr_t cursor = start;

        while (cursor < end_addr)
        {
            MEMORY_BASIC_INFORMATION mbi{};
            if (VirtualQuery(reinterpret_cast<LPCVOID>(cursor), &mbi, sizeof(mbi)) == 0) break;

            const uintptr_t reg_start = std::max(cursor, reinterpret_cast<uintptr_t>(mbi.BaseAddress));
            const uintptr_t reg_end = std::min(end_addr, reinterpret_cast<uintptr_t>(mbi.BaseAddress) + mbi.RegionSize);
            const DWORD prot = mbi.Protect & 0xFF;
            const bool readable = (mbi.State == MEM_COMMIT) &&
                                  ((mbi.Protect & (PAGE_GUARD | PAGE_NOACCESS)) == 0) &&
                                  (prot == PAGE_EXECUTE_READ || prot == PAGE_EXECUTE_READWRITE ||
                                   prot == PAGE_READONLY || prot == PAGE_READWRITE);

            if (readable && reg_end > reg_start && (reg_end - reg_start) >= pat.size())
            {
                const auto* base = reinterpret_cast<const uint8_t*>(reg_start);
                const size_t scan_len = (reg_end - reg_start) - pat.size() + 1;
                for (size_t i = 0; i < scan_len; ++i)
                {
                    bool ok = true;
                    for (size_t j = 0; j < pat.size(); ++j)
                    {
                        if (!pat[j].wildcard && base[i + j] != pat[j].val)
                        {
                            ok = false;
                            break;
                        }
                    }
                    if (ok)
                    {
                        return reg_start + i;
                    }
                }
            }

            if (reg_end <= cursor) break;
            cursor = reg_end;
        }
        return 0;
    }

public:
    void init_module_info()
    {
        HMODULE exe = GetModuleHandleA(nullptr);
        if (exe == nullptr) return;
        game_base_ = reinterpret_cast<uintptr_t>(exe);
        if (!is_readable_memory(game_base_, sizeof(IMAGE_DOS_HEADER))) return;
        const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(game_base_);
        if (dos->e_magic != IMAGE_DOS_SIGNATURE) return;
        const uintptr_t nt_addr = game_base_ + static_cast<uintptr_t>(dos->e_lfanew);
        if (!is_readable_memory(nt_addr, sizeof(IMAGE_NT_HEADERS64))) return;
        const auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS64*>(nt_addr);
        if (nt->Signature != IMAGE_NT_SIGNATURE) return;
        image_size_ = nt->OptionalHeader.SizeOfImage;
    }

    bool scan_sound_system()
    {
        scanned_ = true;
        sound_system_ptr_ = 0;
        if (game_base_ == 0 || image_size_ == 0) init_module_info();
        if (game_base_ == 0 || image_size_ == 0) return false;

        // Upstream dariowouters/ts-fmod-plugin sound_library_t pointer pattern (ETS2/ATS 1.50 - 1.62+)
        const uintptr_t match = scan_pattern_safe(
            "44 38 3b 0f 84 ? ? ? ? 8b 05 ? ? ? ? 48 8b 3d ? ? ? ? 85 c0 74",
            game_base_,
            image_size_);
        if (match == 0 || !is_readable_memory(match + 18, sizeof(int32_t)))
        {
            return false;
        }

        const int32_t rel32 = *reinterpret_cast<const int32_t*>(match + 18);
        const uintptr_t resolved = match + static_cast<intptr_t>(rel32) + 22;
        if (!is_readable_memory(resolved, sizeof(uintptr_t)))
        {
            return false;
        }

        sound_system_ptr_ = resolved;
        return true;
    }

    bool is_available() const { return sound_system_ptr_ != 0; }
    uintptr_t sound_system_rva() const { return (sound_system_ptr_ > game_base_) ? (sound_system_ptr_ - game_base_) : 0; }

    bool read_sound_state(scs_sound_state_t& out)
    {
        out = scs_sound_state_t{};
        if (sound_system_ptr_ == 0 && !scanned_)
        {
            scan_sound_system();
        }
        if (sound_system_ptr_ == 0) return false;
        if (!is_readable_memory(sound_system_ptr_, sizeof(uintptr_t))) return false;

        const uintptr_t lib_ptr = *reinterpret_cast<const uintptr_t*>(sound_system_ptr_);
        if (lib_ptr == 0 || !is_readable_memory(lib_ptr, 0x180)) return false;

        // Read-only validated offsets inside sound_library_t (ETS2/ATS x64, matches dariowouters/ts-fmod-plugin 1.50-1.62+):
        //   +0x0144: uint32_t state (1 = on, 2 = off)
        //   +0x0148: uint8_t  interior_camera (1 = Cabin #1, 0 = Exterior cam)
        //   +0x0149: uint8_t  is_camera_inside (1 = Inside cab, 0 = Outside / leaning out)
        //   +0x014C: float    camera_rotation_in_cabin
        //   +0x0150: float    cabin_out (0.0 inside, 1.0 outside)
        //   +0x0170: float    window_state.x (left window 0.0..1.0)
        //   +0x0174: float    window_state.y (right window 0.0..1.0)
        const uint32_t state = *reinterpret_cast<const uint32_t*>(lib_ptr + 0x0144);
        const uint8_t int_cam = *reinterpret_cast<const uint8_t*>(lib_ptr + 0x0148);
        const uint8_t cam_in = *reinterpret_cast<const uint8_t*>(lib_ptr + 0x0149);
        const float cam_rot = *reinterpret_cast<const float*>(lib_ptr + 0x014C);
        const float cab_out = *reinterpret_cast<const float*>(lib_ptr + 0x0150);
        const float wnd_l = *reinterpret_cast<const float*>(lib_ptr + 0x0170);
        const float wnd_r = *reinterpret_cast<const float*>(lib_ptr + 0x0174);

        // Sanity validation so shifted offsets on future game versions are rejected safely without crashing
        if (state > 4u) return false;
        if (int_cam > 1u || cam_in > 1u) return false;
        if (!std::isfinite(cab_out) || cab_out < -0.05f || cab_out > 1.05f) return false;
        if (!std::isfinite(wnd_l) || wnd_l < -0.05f || wnd_l > 1.05f) return false;
        if (!std::isfinite(wnd_r) || wnd_r < -0.05f || wnd_r > 1.05f) return false;

        out.valid = true;
        out.interior_camera = (int_cam != 0);
        out.is_camera_inside = (cam_in != 0);
        out.cabin_out = std::clamp(cab_out, 0.0f, 1.0f);
        out.camera_rot_cabin = std::isfinite(cam_rot) ? cam_rot : 0.0f;
        out.window_left = std::clamp(wnd_l, 0.0f, 1.0f);
        out.window_right = std::clamp(wnd_r, 0.0f, 1.0f);
        return true;
    }

    bool scan_game_actor()
    {
        actor_scanned_ = true;
        base_ctrl_ptr_ = 0;
        game_actor_offset_ = 0;
        if (game_base_ == 0 || image_size_ == 0) init_module_info();
        if (game_base_ == 0 || image_size_ == 0) return false;

        // Upstream dariowouters/ts-fmod-plugin base_ctrl / game_actor_u pointer pattern (ETS2/ATS 1.50 - 1.62+)
        const uintptr_t match = scan_pattern_safe(
            "48 8b ? ? ? ? ? 48 8b ? 48 8b ? 48 8b 80",
            game_base_,
            image_size_);
        if (match == 0 || !is_readable_memory(match + 16, sizeof(uint32_t)))
        {
            return false;
        }

        const int32_t rel32 = *reinterpret_cast<const int32_t*>(match + 3);
        const uintptr_t resolved = match + static_cast<intptr_t>(rel32) + 7;
        const uint32_t actor_off = *reinterpret_cast<const uint32_t*>(match + 16);
        if (!is_readable_memory(resolved, sizeof(uintptr_t)) || actor_off == 0 || actor_off > 0x10000u)
        {
            return false;
        }

        base_ctrl_ptr_ = resolved;
        game_actor_offset_ = actor_off;
        return true;
    }

    bool read_actor_state(scs_actor_state_t& out, const bool telem_electric, const bool telem_engine)
    {
        out = scs_actor_state_t{};
        if (base_ctrl_ptr_ == 0 && !actor_scanned_)
        {
            scan_game_actor();
        }
        if (base_ctrl_ptr_ == 0 || game_actor_offset_ == 0) return false;
        if (!is_readable_memory(base_ctrl_ptr_, sizeof(uintptr_t))) return false;

        const uintptr_t base_ctrl = *reinterpret_cast<const uintptr_t*>(base_ctrl_ptr_);
        if (base_ctrl == 0 || !is_readable_memory(base_ctrl + game_actor_offset_, sizeof(uintptr_t))) return false;

        const uintptr_t actor_ptr = *reinterpret_cast<const uintptr_t*>(base_ctrl + game_actor_offset_);
        if (actor_ptr == 0 || !is_readable_memory(actor_ptr, 0x0390)) return false;

        // ETS2/ATS 1.62 x64 game_actor_u offsets (read-only):
        //   +0x01B8: uint32_t engine_state (0 = off, 1 = cranking, 2 = running, 3 = shutting down)
        //   +0x01BC: uint8_t  ignition (0 or 1)
        //   +0x0388: float    turbo_pressure (0.0..1.0)
        const uint32_t eng_state = *reinterpret_cast<const uint32_t*>(actor_ptr + 0x01B8);
        const uint8_t ign_raw = *reinterpret_cast<const uint8_t*>(actor_ptr + 0x01BC);
        const float turbo_raw = *reinterpret_cast<const float*>(actor_ptr + 0x0388);

        // Strict sanity & SCS Telemetry cross-validation so shifted offsets on future patches fall back safely
        if (eng_state > 3u || ign_raw > 1u) return false;
        if (telem_engine && eng_state == 0u) return false;
        if (!telem_electric && ign_raw != 0u && eng_state == 0u) return false;

        out.valid = true;
        out.engine_state = eng_state;
        out.ignition = (ign_raw != 0u);
        if (std::isfinite(turbo_raw) && turbo_raw >= 0.0f && turbo_raw <= 1.25f)
        {
            out.has_turbo = true;
            out.turbo_pressure = std::clamp(turbo_raw, 0.0f, 1.0f);
        }
        return true;
    }
};
