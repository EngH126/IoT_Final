package com.iotfinal.target;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/** The Android target follows the anchor's configuration and publishes local timing only. */
public final class RangingClient {
    private static final int VERSION = 2;
    private static final int SOCKET_TIMEOUT_MS = 12_000;
    private final AtomicBoolean stopRequested = new AtomicBoolean();

    public interface Armed {
        void send() throws IOException;
    }

    public interface Cancellation {
        boolean requested();
    }

    public interface AudioFactory {
        RoundAudio open(RangingProfile profile) throws IOException, InterruptedException;
    }

    public interface RoundAudio extends AutoCloseable {
        AudioMeasurement measure(Armed armed, boolean pilot, Cancellation cancellation)
                throws IOException, InterruptedException;
        void stopPilot();
        @Override void close();
    }

    public static final class AudioMeasurement {
        final Double deltaSamples;
        final Double receivedSnrDb;
        final String status;

        public AudioMeasurement(Double deltaSamples, Double receivedSnrDb, String status) {
            this.deltaSamples = deltaSamples;
            this.receivedSnrDb = receivedSnrDb;
            this.status = status;
        }
    }

    public interface Listener {
        void onReady(RangingProfile profile);
        void onResult(int reading, Double distanceMeters, String source, String reason, String audioStatus);
        void onPhaseState(String state, String reason);
    }

    public static final class Rejected extends IOException {
        Rejected(String reason) {
            super(reason);
        }
    }

    public void requestStop() {
        stopRequested.set(true);
    }

    public void run(String host, int port, AudioFactory audioFactory, Listener listener)
            throws IOException, InterruptedException {
        try (Socket socket = new Socket()) {
            socket.connect(new InetSocketAddress(host, port), 3000);
            socket.setSoTimeout(SOCKET_TIMEOUT_MS);
            socket.setTcpNoDelay(true);
            RangingWire wire = new RangingWire(socket);
            wire.send(RangingWire.message("start").put("version", VERSION).put("target_device", "android"));

            JSONObject ready = wire.receive();
            if ("rejected".equals(ready.getString("type"))) {
                throw new Rejected(ready.optString("reason"));
            }
            if (!"ready".equals(ready.getString("type")) || ready.getInt("version") != VERSION
                    || !ready.has("settings") || !ready.has("audio_frames")) {
                throw new Rejected("请在电脑使用支持安卓配参的新版程序。");
            }

            RangingProfile profile = new RangingProfile(ready, wire);
            try (RoundAudio audio = audioFactory.open(profile)) {
                wire.send(RangingWire.message("configured"));
                socket.setSoTimeout(100);
                listener.onReady(profile);
                new Exchange(wire, audio, profile, listener).run();
            }
        } catch (JSONException error) {
            throw new IOException("电脑返回了无法解析的测距消息。", error);
        }
    }

    private final class Exchange {
        private final RangingWire wire;
        private final RoundAudio audio;
        private final RangingProfile profile;
        private final Listener listener;
        private final Map<Integer, String> pendingAudio = new HashMap<>();
        private boolean stopSent;
        private int round;
        private int absoluteResults;
        private int reading;
        private int pilotRound;

        Exchange(RangingWire wire, RoundAudio audio, RangingProfile profile, Listener listener) {
            this.wire = wire;
            this.audio = audio;
            this.profile = profile;
            this.listener = listener;
        }

        void run() throws IOException, JSONException, InterruptedException {
            while (true) {
                JSONObject message = receive();
                switch (message.getString("type")) {
                    case "begin":
                        begin(message);
                        break;
                    case "result":
                        result(message);
                        break;
                    case "phase_state":
                        phaseState(message);
                        break;
                    case "pilot_stop":
                        stopPilot(message);
                        break;
                    case "stop":
                        audio.stopPilot();
                        wire.send(RangingWire.message("stopped"));
                        return;
                    default:
                        throw new IOException("电脑返回了意外的测距消息。");
                }
            }
        }

        private JSONObject receive() throws IOException, JSONException {
            long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(SOCKET_TIMEOUT_MS);
            while (true) {
                if (stopRequested.get() && !stopSent) {
                    audio.stopPilot();
                    wire.send(RangingWire.message("stop_requested"));
                    stopSent = true;
                }
                try {
                    return wire.receive();
                } catch (SocketTimeoutException timeout) {
                    if (System.nanoTime() >= deadline) {
                        throw timeout;
                    }
                }
            }
        }

        private void begin(JSONObject message) throws IOException, JSONException, InterruptedException {
            final int number = round + 1;
            boolean pilot = message.getBoolean("pilot");
            int pendingLimit = profile.pipelined ? 2 : 1;
            if (message.getInt("round") != number || pilotRound != 0 || pendingAudio.size() >= pendingLimit
                    || (pilot && !profile.tracking)) {
                throw new IOException("电脑发来了无效的测距轮次。");
            }
            round = number;
            if (pilot) {
                pilotRound = round;
            }
            Armed armed = () -> wire.send(RangingWire.roundMessage("armed", number));
            AudioMeasurement measurement;
            if (stopRequested.get()) {
                armed.send();
                measurement = new AudioMeasurement(null, null, "cancelled");
            } else {
                measurement = audio.measure(armed, pilot, stopRequested::get);
            }
            pendingAudio.put(round, measurement.status);
            JSONObject timing = RangingWire.roundMessage("timing", round);
            timing.put("delta_samples", nullable(measurement.deltaSamples));
            timing.put("sample_rate", measurement.deltaSamples == null ? JSONObject.NULL : profile.sampleRate);
            timing.put("received_snr_db", nullable(measurement.receivedSnrDb));
            timing.put("audio_status", measurement.status);
            wire.send(timing);
        }

        private void result(JSONObject message) throws IOException, JSONException {
            String source = message.getString("source");
            if (message.getInt("round") != ++reading) {
                throw new IOException("电脑返回的读数编号不匹配。");
            }
            String status = "";
            if ("absolute".equals(source)) {
                status = pendingAudio.remove(++absoluteResults);
                if (status == null) {
                    throw new IOException("电脑返回了尚未测量的轮次。");
                }
            } else if (!"phase".equals(source) || pilotRound == 0) {
                throw new IOException("电脑返回了意外的距离来源。");
            }
            Double distance = message.isNull("distance_m") ? null : message.getDouble("distance_m");
            if (distance != null && (distance.isNaN() || distance.isInfinite() || distance < 0)) {
                throw new IOException("电脑返回了无效距离。");
            }
            listener.onResult(reading, distance, source, message.optString("reason", ""), status);
        }

        private void phaseState(JSONObject message) throws IOException, JSONException {
            String state = message.getString("state");
            if (pilotRound == 0 || (!"tracking".equals(state) && !"reacquiring".equals(state))) {
                throw new IOException("电脑返回了无效的相位状态。");
            }
            listener.onPhaseState(state, message.optString("reason", ""));
        }

        private void stopPilot(JSONObject message) throws IOException, JSONException {
            if (pilotRound == 0 || message.getInt("round") != pilotRound) {
                throw new IOException("电脑返回了无效的导频轮次。");
            }
            audio.stopPilot();
            wire.send(RangingWire.roundMessage("pilot_stopped", pilotRound));
            pilotRound = 0;
        }
    }

    private static Object nullable(Double value) {
        return value == null ? JSONObject.NULL : value;
    }
}
