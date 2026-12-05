package com.iotfinal.target;

import android.util.Base64;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;

/** Bounded JSON lines and little-endian PCM chunks on the ranging connection. */
final class RangingWire {
    private static final int MAX_LINE_BYTES = 4096;
    private static final int MAX_WAVEFORM_FRAMES = 4_000_000;
    private final InputStream input;
    private final OutputStream output;
    private final ByteArrayOutputStream line = new ByteArrayOutputStream();

    RangingWire(Socket socket) throws IOException {
        input = new BufferedInputStream(socket.getInputStream());
        output = socket.getOutputStream();
    }

    void send(JSONObject message) throws IOException {
        output.write((message.toString() + "\n").getBytes(StandardCharsets.UTF_8));
        output.flush();
    }

    JSONObject receive() throws IOException, JSONException {
        while (true) {
            int octet = input.read();
            if (octet < 0) {
                throw new IOException("电脑已断开连接。");
            }
            if (octet == '\n') {
                JSONObject message = new JSONObject(line.toString(StandardCharsets.UTF_8.name()));
                line.reset();
                return message;
            }
            if (line.size() == MAX_LINE_BYTES) {
                throw new IOException("测距消息超过长度限制。");
            }
            line.write(octet);
        }
    }

    short[] readWaveform(String name, int frames) throws IOException, JSONException {
        if (frames < 3 || frames > MAX_WAVEFORM_FRAMES) {
            throw new IOException("参考信号长度超出手机支持范围。");
        }
        short[] pcm = new short[frames];
        for (int offset = 0; offset < frames;) {
            JSONObject chunk = receive();
            if (!"audio_data".equals(chunk.getString("type")) || !name.equals(chunk.getString("name"))
                    || offset != chunk.getInt("offset")) {
                throw new IOException("参考信号数据不完整。");
            }
            byte[] bytes;
            try {
                bytes = Base64.decode(chunk.getString("pcm"), Base64.DEFAULT);
            } catch (IllegalArgumentException error) {
                throw new IOException("无法解码参考信号。", error);
            }
            int count = bytes.length / Short.BYTES;
            if (count == 0 || bytes.length % Short.BYTES != 0 || count > frames - offset) {
                throw new IOException("参考信号数据长度无效。");
            }
            ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer().get(pcm, offset, count);
            offset += count;
        }
        return pcm;
    }

    static JSONObject message(String type) throws JSONException {
        return new JSONObject().put("type", type);
    }

    static JSONObject roundMessage(String type, int round) throws IOException {
        try {
            return message(type).put("round", round);
        } catch (JSONException error) {
            throw new IOException("无法生成测距消息。", error);
        }
    }
}
