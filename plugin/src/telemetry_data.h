#pragma once

#include <cstdint>
#include <string>
#include "scssdk/scssdk_value.h"

struct telemetry_data_t
{
    // Powertrain & Engine
    bool electric_enabled = false;
    bool engine_enabled = false;
    float rpm = 0.0f;
    float rpm_limit = 2500.0f;
    int32_t gear = 0;
    float speed = 0.0f;

    // Pedals & Controls
    float effective_throttle = 0.0f;
    float effective_brake = 0.0f;
    float effective_clutch = 0.0f;
    float cruise_control = 0.0f;

    // Brakes & Pneumatics
    bool engine_brake = false;
    bool park_brake_on = false;
    uint32_t retarder_level = 0;
    uint32_t retarder_steps = 0;
    float brake_air_pressure = 120.0f;
    bool brake_air_pressure_warning = false;
    bool brake_air_pressure_emergency = false;

    // Lights & Cabin Sticks
    bool lblinker = false;
    bool rblinker = false;
    bool light_lblinker = false;
    bool light_rblinker = false;
    bool light_parking = false;
    bool light_low_beam = false;
    bool high_beam = false;
    bool light_beacon = false;
    bool wipers = false;

    // Dashboard Warnings
    bool fuel_warning = false;
    bool oil_pressure_warning = false;
    bool water_temperature_warning = false;
    bool battery_voltage_warning = false;

    // Navigation & Head
    float navigation_speed_limit = 0.0f;
    scs_value_fplacement_t head_offset{};
    scs_value_fvector_t head_position{};
    bool has_head_position = false;

    // Truck Identity (populated via SCS_TELEMETRY_EVENT_configuration)
    std::string truck_id;
    std::string truck_brand_id;
    std::string truck_brand;
    std::string truck_name;
};
