#!/usr/bin/env python3
"""Patch Mesen libretro.cpp so retro_set_* callbacks work before retro_init().

LibretroDroid calls retro_set_video_refresh/audio/input BEFORE retro_init(),
but Mesen dereferences _console/_keyManager there (created in retro_init) -> SIGSEGV.
"""
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
src = path.read_text(encoding="utf-8")


def rep(old: str, new: str) -> None:
    global src
    if src.count(old) != 1:
        raise SystemExit(f"[PATCH] target not found exactly once: {old!r}")
    src = src.replace(old, new, 1)


rep(
    "RETRO_API void retro_init()",
    "static retro_video_refresh_t _pendingVideoCb = nullptr;\n"
    "\tstatic retro_audio_sample_batch_t _pendingAudioCb = nullptr;\n"
    "\tstatic retro_input_poll_t _pendingPollCb = nullptr;\n"
    "\tstatic retro_input_state_t _pendingStateCb = nullptr;\n\n"
    "\tRETRO_API void retro_init()",
)

rep(
    "if (env_cb(RETRO_ENVIRONMENT_GET_INPUT_BITMASKS, NULL))",
    "if(_pendingVideoCb) _console->GetVideoRenderer()->SetVideoCallback(_pendingVideoCb);\n"
    "\t\tif(_pendingAudioCb) _console->GetSoundMixer()->SetSendAudioSample(_pendingAudioCb);\n"
    "\t\tif(_pendingPollCb) _keyManager->SetPollInput(_pendingPollCb);\n"
    "\t\tif(_pendingStateCb) _keyManager->SetGetInputState(_pendingStateCb);\n\n"
    "\t\tif (env_cb(RETRO_ENVIRONMENT_GET_INPUT_BITMASKS, NULL))",
)

rep(
    "_console->GetVideoRenderer()->SetVideoCallback(sendFrame);",
    "_pendingVideoCb = sendFrame;\n"
    "\t\tif(_console) _console->GetVideoRenderer()->SetVideoCallback(sendFrame);",
)
rep(
    "_console->GetSoundMixer()->SetSendAudioSample(audioSampleBatch);",
    "_pendingAudioCb = audioSampleBatch;\n"
    "\t\tif(_console) _console->GetSoundMixer()->SetSendAudioSample(audioSampleBatch);",
)
rep(
    "_keyManager->SetPollInput(pollInput);",
    "_pendingPollCb = pollInput;\n"
    "\t\tif(_keyManager) _keyManager->SetPollInput(pollInput);",
)
rep(
    "_keyManager->SetGetInputState(getInputState);",
    "_pendingStateCb = getInputState;\n"
    "\t\tif(_keyManager) _keyManager->SetGetInputState(getInputState);",
)

path.write_text(src, encoding="utf-8")
print(f"[PATCH] OK -> {path}")
