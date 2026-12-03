#!/bin/bash
# Test rig: PulseAudio with virtual speakers and a FIFO-fed virtual microphone (/tmp/vmic.fifo, s16le 48 kHz mono).
export XDG_RUNTIME_DIR=/tmp/xdg-runtime; mkdir -p $XDG_RUNTIME_DIR; chmod 700 $XDG_RUNTIME_DIR
if ! pactl info >/dev/null 2>&1; then
  pulseaudio -D --exit-idle-time=-1 --disallow-exit --log-target=file:/tmp/pulse.log -n \
    --load="module-native-protocol-unix" \
    --load="module-null-sink sink_name=speakers sink_properties=device.description=Virtual_Speakers" \
    --load="module-pipe-source source_name=vmic file=/tmp/vmic.fifo format=s16le rate=48000 channels=1 source_properties=device.description=Virtual_Microphone" 2>/tmp/pulse.err
  sleep 1
fi
pactl set-default-sink speakers; pactl set-default-source vmic
