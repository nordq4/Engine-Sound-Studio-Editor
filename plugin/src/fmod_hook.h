#pragma once

// Patch-independent MinHook interceptor for ETS2/ATS's built-in fmodstudio.dll:
//   1. Captures real continuous float values (0.0..1.0) for wnd_left, wnd_right, and cabin_out
//      WITHOUT altering the game's own ambient/traffic/rain cabin filter (zero tin-can leakage!).
//   2. Reads ETS2/ATS's own bus:/outside paused state on the game's FMOD update thread so Escape,
//      Service (СТО), Garage, Map, Dealer, Photo Mode, and Convoy menus ALWAYS silence our plugin.
//   3. Surgically mutes/unmutes ETS2/ATS's stock truck buses (truck_engine, truck_exhaust, truck_turbo,
//      etc.) directly inside the game's live FMOD Studio System — ZERO edits to config_local.cfg and
//      ZERO zeroing of in-game audio settings sliders!

#include <cstdint>
#include <scssdk/scssdk.h>

namespace fmod_hook
{
    enum stock_mute_bits_t : uint32_t
    {
        STOCK_MUTE_NONE     = 0u,
        STOCK_MUTE_ENGINE   = 1u << 0,
        STOCK_MUTE_EXHAUST  = 1u << 1,
        STOCK_MUTE_TURBO    = 1u << 2,
        STOCK_MUTE_EFFECTS  = 1u << 3,
        STOCK_MUTE_INTERIOR = 1u << 4,
        STOCK_MUTE_ENV      = 1u << 5,
        STOCK_MUTE_NAV      = 1u << 6
    };

    struct intercepted_state_t
    {
        bool installed = false;
        bool active = false;            // true once at least one game FMOD parameter has been intercepted
        bool game_audio_paused = false; // true when ETS2/ATS itself paused bus:/outside (Escape/СТО/Menu)
        float wnd_left = 0.0f;          // 0.0..1.0
        float wnd_right = 0.0f;         // 0.0..1.0
        float cabin_out = 0.0f;         // 0.0..1.0 (0 = interior cabin, 1 = exterior cam / lean-out)
        uint32_t hit_count = 0;
        uint32_t muted_stock_mask = 0;
    };

    // Register our own plugin FMOD::Studio::System* so our calls pass straight through unintercepted.
    void set_plugin_system(void* plugin_fmod_system);

    // Kept for API compatibility; game's own FMOD global params are preserved unmodified to prevent tin-can bleed.
    void set_override_game_params(bool override_to_open);

    // Set bitmask of ETS2/ATS stock FMOD buses to mute directly in memory (0 = restore all immediately).
    void set_stock_mute_mask(uint32_t mask);

    // Install MinHook detours on fmodstudio.dll exports. Safe to call once in scs_telemetry_init().
    bool install(scs_log_t scs_log);

    // Unmute any stock buses we muted & remove all MinHook detours cleanly on scs_telemetry_shutdown().
    void shutdown();

    // Lock-free snapshot of the latest intercepted wnd_left, wnd_right, cabin_out & pause state.
    intercepted_state_t read_state();
}
