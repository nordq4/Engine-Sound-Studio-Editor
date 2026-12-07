#pragma once

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdint>
#include <string>
#include <unordered_map>
#include <windows.h>
#include "fmod/fmod_common.h"

namespace common
{
    inline constexpr const char* plugin_name = "TS-Sound-Studio";
    inline constexpr const char* plugin_version = "3.2.0";

    inline bool is_remote_event(const std::string& lower_path)
    {
        return (lower_path.rfind("remote/", 0) == 0 ||
                lower_path.rfind("remote_", 0) == 0 ||
                lower_path.find("/remote/") != std::string::npos ||
                lower_path.find("/remote_") != std::string::npos);
    }

    inline FMOD_GUID get_guid(const std::string& s_guid)
    {
        FMOD_GUID guid{};
        unsigned int d1 = 0;
        unsigned int d2 = 0, d3 = 0;
        unsigned int d4[8] = {0};

        std::sscanf(s_guid.c_str(),
                    "{%8x-%4x-%4x-%2x%2x-%2x%2x%2x%2x%2x%2x}",
                    &d1, &d2, &d3,
                    &d4[0], &d4[1], &d4[2], &d4[3],
                    &d4[4], &d4[5], &d4[6], &d4[7]);

        guid.Data1 = static_cast<unsigned int>(d1);
        guid.Data2 = static_cast<unsigned short>(d2);
        guid.Data3 = static_cast<unsigned short>(d3);
        for (int i = 0; i < 8; ++i)
        {
            guid.Data4[i] = static_cast<unsigned char>(d4[i]);
        }
        return guid;
    }

    inline bool cmpf(const float a, const float b, const float epsilon = 0.005f)
    {
        return std::fabs(a - b) < epsilon;
    }

    inline std::string to_lower(std::string s)
    {
        std::transform(s.begin(), s.end(), s.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        return s;
    }

    inline std::string to_upper(std::string s)
    {
        std::transform(s.begin(), s.end(), s.begin(),
                       [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
        return s;
    }

    inline std::string trim(const std::string& s)
    {
        const auto start = s.find_first_not_of(" \t\r\n");
        if (start == std::string::npos) return "";
        const auto end = s.find_last_not_of(" \t\r\n");
        return s.substr(start, end - start + 1);
    }

    inline int parse_virtual_key(const std::string& key_str)
    {
        const std::string k = to_upper(trim(key_str));
        if (k.empty() || k == "NONE" || k == "DISABLED") return 0;

        static const std::unordered_map<std::string, int> key_map = {
            {"F1", VK_F1}, {"F2", VK_F2}, {"F3", VK_F3}, {"F4", VK_F4},
            {"F5", VK_F5}, {"F6", VK_F6}, {"F7", VK_F7}, {"F8", VK_F8},
            {"F9", VK_F9}, {"F10", VK_F10}, {"F11", VK_F11}, {"F12", VK_F12},
            {"F13", VK_F13}, {"F14", VK_F14}, {"F15", VK_F15}, {"F16", VK_F16},
            {"F17", VK_F17}, {"F18", VK_F18}, {"F19", VK_F19}, {"F20", VK_F20},
            {"F21", VK_F21}, {"F22", VK_F22}, {"F23", VK_F23}, {"F24", VK_F24},
            {"END", VK_END}, {"HOME", VK_HOME}, {"INSERT", VK_INSERT}, {"INS", VK_INSERT},
            {"DELETE", VK_DELETE}, {"DEL", VK_DELETE},
            {"PAGEUP", VK_PRIOR}, {"PGUP", VK_PRIOR}, {"PRIOR", VK_PRIOR},
            {"PAGEDOWN", VK_NEXT}, {"PGDN", VK_NEXT}, {"NEXT", VK_NEXT},
            {"PAUSE", VK_PAUSE}, {"BREAK", VK_PAUSE}, {"SCROLLLOCK", VK_SCROLL},
            {"PRINTSCREEN", VK_SNAPSHOT}, {"SPACE", VK_SPACE}, {"TAB", VK_TAB},
            {"BACKSPACE", VK_BACK}, {"ENTER", VK_RETURN}, {"RETURN", VK_RETURN},
            {"ESC", VK_ESCAPE}, {"ESCAPE", VK_ESCAPE},
            {"UP", VK_UP}, {"DOWN", VK_DOWN}, {"LEFT", VK_LEFT}, {"RIGHT", VK_RIGHT},
            {"NUMPAD0", VK_NUMPAD0}, {"NUMPAD1", VK_NUMPAD1}, {"NUMPAD2", VK_NUMPAD2},
            {"NUMPAD3", VK_NUMPAD3}, {"NUMPAD4", VK_NUMPAD4}, {"NUMPAD5", VK_NUMPAD5},
            {"NUMPAD6", VK_NUMPAD6}, {"NUMPAD7", VK_NUMPAD7}, {"NUMPAD8", VK_NUMPAD8},
            {"NUMPAD9", VK_NUMPAD9},
            {"KP_0", VK_NUMPAD0}, {"KP_1", VK_NUMPAD1}, {"KP_2", VK_NUMPAD2},
            {"KP_3", VK_NUMPAD3}, {"KP_4", VK_NUMPAD4}, {"KP_5", VK_NUMPAD5},
            {"KP_6", VK_NUMPAD6}, {"KP_7", VK_NUMPAD7}, {"KP_8", VK_NUMPAD8},
            {"KP_9", VK_NUMPAD9},
            {"MULTIPLY", VK_MULTIPLY}, {"ADD", VK_ADD}, {"SUBTRACT", VK_SUBTRACT},
            {"DECIMAL", VK_DECIMAL}, {"DIVIDE", VK_DIVIDE},
            {"[", VK_OEM_4}, {"BRACKETLEFT", VK_OEM_4},
            {"]", VK_OEM_6}, {"BRACKETRIGHT", VK_OEM_6},
            {";", VK_OEM_1}, {"SEMICOLON", VK_OEM_1},
            {"'", VK_OEM_7}, {"APOSTROPHE", VK_OEM_7},
            {",", VK_OEM_COMMA}, {"COMMA", VK_OEM_COMMA},
            {".", VK_OEM_PERIOD}, {"PERIOD", VK_OEM_PERIOD},
            {"/", VK_OEM_2}, {"SLASH", VK_OEM_2},
            {"\\", VK_OEM_5}, {"BACKSLASH", VK_OEM_5},
            {"-", VK_OEM_MINUS}, {"MINUS", VK_OEM_MINUS},
            {"=", VK_OEM_PLUS}, {"EQUAL", VK_OEM_PLUS},
            {"`", VK_OEM_3}, {"GRAVE", VK_OEM_3},
            {"MUTE", VK_VOLUME_MUTE}, {"VOLUMEMUTE", VK_VOLUME_MUTE}
        };

        const auto it = key_map.find(k);
        if (it != key_map.end())
        {
            return it->second;
        }

        if (k.size() == 1 && ((k[0] >= 'A' && k[0] <= 'Z') || (k[0] >= '0' && k[0] <= '9')))
        {
            return static_cast<int>(k[0]);
        }

        // Allow numeric VK code (decimal or 0x hex)
        try
        {
            if (k.rfind("0X", 0) == 0)
            {
                return std::stoi(k.substr(2), nullptr, 16);
            }
            return std::stoi(k);
        }
        catch (...)
        {
            return 0;
        }
    }
}
