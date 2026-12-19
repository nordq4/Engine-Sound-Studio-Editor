#include "pch.h"
#include "fmod_event.h"

FMOD_RESULT fmod_event::load_event_description()
{
    if (fmod_system_ == nullptr) return FMOD_ERR_INVALID_HANDLE;
    if (event_desc_ == nullptr)
    {
        return fmod_system_->getEventByID(&guid_, &event_desc_);
    }
    return FMOD_OK;
}

fmod_event::fmod_event(FMOD::Studio::System* fmod_system, const std::string& s_guid)
    : guid_(common::get_guid(s_guid))
    , fmod_system_(fmod_system)
{
}

FMOD_RESULT fmod_event::create_event_instance()
{
    if (fmod_system_ == nullptr) return FMOD_ERR_INVALID_HANDLE;
    FMOD_RESULT res = FMOD_OK;
    if (event_instance_ == nullptr)
    {
        if (event_desc_ == nullptr)
        {
            res = load_event_description();
            if (res != FMOD_OK) return res;
        }
        res = event_desc_->createInstance(&event_instance_);
    }
    return res;
}

FMOD_RESULT fmod_event::release()
{
    FMOD_RESULT res = FMOD_OK;
    if (event_instance_ != nullptr)
    {
        event_instance_->stop(FMOD_STUDIO_STOP_IMMEDIATE);
        res = event_instance_->release();
        event_instance_ = nullptr;
    }
    event_desc_ = nullptr;
    return res;
}

FMOD_RESULT fmod_event::get_instance(FMOD::Studio::EventInstance** inst)
{
    FMOD_RESULT res = FMOD_OK;
    if (event_instance_ == nullptr)
    {
        res = create_event_instance();
        if (res != FMOD_OK) return res;
    }
    *inst = event_instance_;
    return res;
}

FMOD_RESULT fmod_event::set_parameter_by_name(const char* name, const float value) const
{
    if (event_instance_ == nullptr) return FMOD_ERR_NOTREADY;
    return event_instance_->setParameterByName(name, value);
}

FMOD_RESULT fmod_event::start() const
{
    if (event_instance_ == nullptr) return FMOD_ERR_NOTREADY;
    return event_instance_->start();
}

FMOD_RESULT fmod_event::stop(const FMOD_STUDIO_STOP_MODE mode) const
{
    if (event_instance_ == nullptr) return FMOD_ERR_NOTREADY;
    return event_instance_->stop(mode);
}

FMOD_RESULT fmod_event::set_volume(const float value) const
{
    if (event_instance_ == nullptr) return FMOD_ERR_NOTREADY;
    return event_instance_->setVolume(value);
}

FMOD_RESULT fmod_event::set_paused(const bool paused) const
{
    if (event_instance_ == nullptr) return FMOD_ERR_NOTREADY;
    return event_instance_->setPaused(paused);
}

FMOD_RESULT fmod_event::set_3d_attributes(const float x, const float y, const float z) const
{
    if (event_instance_ == nullptr) return FMOD_ERR_NOTREADY;
    FMOD_3D_ATTRIBUTES attrs{};
    attrs.position = {x, y, z};
    attrs.velocity = {0.0f, 0.0f, 0.0f};
    attrs.forward = {0.0f, 0.0f, 1.0f};
    attrs.up = {0.0f, 1.0f, 0.0f};
    return event_instance_->set3DAttributes(&attrs);
}

FMOD_RESULT fmod_event::get_playback_state(FMOD_STUDIO_PLAYBACK_STATE* state) const
{
    if (event_instance_ == nullptr) return FMOD_ERR_NOTREADY;
    return event_instance_->getPlaybackState(state);
}
