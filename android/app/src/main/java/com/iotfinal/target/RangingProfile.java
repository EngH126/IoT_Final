package com.iotfinal.target;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;

/** Negotiated parameters and PCM references for a single Android target session. */
public final class RangingProfile {
    public final String method;
    public final boolean pipelined;
    public final boolean tracking;
    public final int sampleRate;
    public final long detectionTimeoutMs;
    public final double startHz;
    public final double endHz;
    final short[] anchor;
    final short[] reply;
    final short[] pilot;

    RangingProfile(JSONObject ready, RangingWire wire) throws IOException, JSONException {
        JSONObject settings = ready.getJSONObject("settings");
        JSONObject chirp = settings.getJSONObject("chirp");
        method = settings.getString("method");
        String scheduling = settings.getString("scheduling");
        pipelined = "pipeline".equals(scheduling);
        tracking = !settings.isNull("tracking");
        sampleRate = settings.getInt("sample_rate");
        double timeout = settings.getDouble("chirp_timeout");
        startHz = chirp.getDouble("start_hz");
        endHz = chirp.getDouble("end_hz");
        if ((!method.equals("BeepBeep") && !method.equals("FAR"))
                || (!pipelined && !"serial".equals(scheduling))
                || (tracking && pipelined) || sampleRate <= 0
                || !(0 < startHz && startHz < endHz && endHz < sampleRate / 2.0)
                || !(timeout > 0 && timeout < Long.MAX_VALUE / 1_000.0)) {
            throw new IOException("电脑下发了不支持的测距配置。");
        }
        detectionTimeoutMs = Math.max(1, Math.round(timeout * 1_000));
        JSONObject frames = ready.getJSONObject("audio_frames");
        anchor = wire.readWaveform("anchor", frames.getInt("anchor"));
        reply = wire.readWaveform("target", frames.getInt("target"));
        pilot = tracking ? wire.readWaveform("pilot", frames.getInt("pilot")) : null;
        if (anchor.length != reply.length || ("FAR".equals(method) && (reply.length & 1) != 0)) {
            throw new IOException("电脑下发的参考信号长度不一致。");
        }
    }
}
