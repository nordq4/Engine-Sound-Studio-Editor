#pragma once

#include <cassert>
#include "scssdk/scssdk_telemetry.h"

SCSAPI_VOID telemetry_store_bool(const scs_string_t name, const scs_u32_t index, const scs_value_t* const value,
                                 const scs_context_t context)
{
    (void)name;
    (void)index;
    assert(context);
    auto* storage = static_cast<bool*>(context);

    if (value)
    {
        assert(value->type == SCS_VALUE_TYPE_bool);
        *storage = (value->value_bool.value != 0);
    }
    else
    {
        *storage = false;
    }
}

SCSAPI_VOID telemetry_store_float(const scs_string_t name, const scs_u32_t index, const scs_value_t* const value,
                                  const scs_context_t context)
{
    (void)name;
    (void)index;
    assert(context);
    auto* storage = static_cast<scs_float_t*>(context);

    if (value)
    {
        assert(value->type == SCS_VALUE_TYPE_float);
        *storage = value->value_float.value;
    }
    else
    {
        *storage = 0.0f;
    }
}

SCSAPI_VOID telemetry_store_s32(const scs_string_t name, const scs_u32_t index, const scs_value_t* const value,
                                const scs_context_t context)
{
    (void)name;
    (void)index;
    assert(context);
    auto* storage = static_cast<scs_s32_t*>(context);

    if (value)
    {
        assert(value->type == SCS_VALUE_TYPE_s32);
        *storage = value->value_s32.value;
    }
    else
    {
        *storage = 0;
    }
}

SCSAPI_VOID telemetry_store_u32(const scs_string_t name, const scs_u32_t index, const scs_value_t* const value,
                                const scs_context_t context)
{
    (void)name;
    (void)index;
    assert(context);
    auto* storage = static_cast<scs_u32_t*>(context);

    if (value)
    {
        assert(value->type == SCS_VALUE_TYPE_u32);
        *storage = value->value_u32.value;
    }
    else
    {
        *storage = 0;
    }
}

SCSAPI_VOID telemetry_store_fplacement(const scs_string_t name, const scs_u32_t index, const scs_value_t* const value,
                                       const scs_context_t context)
{
    (void)name;
    (void)index;
    assert(context);
    auto* storage = static_cast<scs_value_fplacement_t*>(context);

    if (value)
    {
        assert(value->type == SCS_VALUE_TYPE_fplacement);
        *storage = value->value_fplacement;
    }
    else
    {
        storage->position.x = 0.0f;
        storage->position.y = 0.0f;
        storage->position.z = 0.0f;
        storage->orientation.heading = 0.0f;
        storage->orientation.pitch = 0.0f;
        storage->orientation.roll = 0.0f;
    }
}
