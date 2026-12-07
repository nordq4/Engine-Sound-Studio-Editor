#pragma once

// Patch-independent MinHook interceptor for ETS2/ATS's built-in fmodstudio.dll global parameters
// (wnd_left, wnd_right, cabin_out).
//
// How it works:
//   - Hooks both C API (FMOD_Studio_System_SetParameterByName / ByID / ByIDs) and C++ API
//     (FMOD::Studio::System::setParameterByName / ByID / ByIDs) inside fmodstudio.dll.
//   - Ignores calls made on our plugin's own FMOD::Studio::System* instance.
//   - Captures the game's real continuous float values (0.0..1.0) for wnd_left, wnd_right, and cabin_out
//     regardless of game version (1.50..1.62+..future) and regardless of keyboard / wheel / gamepad / mouse input.
//   - When override_game_params is enabled (our cabin muffling active), passes 1.0f into the game's FMOD
//     for wnd_left / wnd_right / cabin_out to disable SCS's tin-can cabin filter while driving our own
//     warm Butterworth LPF + Low-Shelf DSP with the exact intercepted 0.0..1.0 values.

#include <cstdint>
#include <scssdk/scssdk.h>

namespace fmod_hook
{
    struct intercepted_state_t
    {
        bool installed = false;
        bool active = false;        // true once at least one game FMOD parameter has been intercepted
        float wnd_left = 0.0f;      // 0.0..1.0
        float wnd_right = 0.0f;     // 0.0..1.0
        float cabin_out = 0.0f;     // 0.0..1.0 (0 = interior cabin, 1 = exterior cam / lean-out)
        uint32_t hit_count = 0;
    };

    // Register our own plugin FMOD::Studio::System* so our calls pass straight through unintercepted.
    void set_plugin_system(void* plugin_fmod_system);

    // Control whether intercepted game calls for wnd_left/wnd_right/cabin_out are overridden to 1.0f.
    void set_override_game_params(bool override_to_open);

    // Install MinHook detours on fmodstudio.dll exports. Safe to call once in scs_telemetry_init().
    bool install(scs_log_t scs_log);

    // Disable & remove all MinHook detours cleanly on scs_telemetry_shutdown().
    void shutdown();

    // Lock-free snapshot of the latest intercepted wnd_left, wnd_right, cabin_out values.
    intercepted_state_t read_state();
}
