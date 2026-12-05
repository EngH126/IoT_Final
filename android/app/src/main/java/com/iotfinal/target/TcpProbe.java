package com.iotfinal.target;

import java.io.IOException;
import java.io.OutputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

/** Sends a nonce to the standalone PC probe and verifies the matching reply. */
public final class TcpProbe {
    private static final int TIMEOUT_MS = 3000;

    private TcpProbe() {
    }

    public static long roundTrip(String host, int port) throws IOException {
        long started = System.nanoTime();
        request(host, port, "PING", "PONG");
        return TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started);
    }

    public static void requestPlayback(String host, int port) throws IOException {
        request(host, port, "PLAY", "PLAYING");
    }

    public static final class PlaybackDisabled extends IOException {
    }

    private static void request(String host, int port, String command, String expected) throws IOException {
        String token = UUID.randomUUID().toString();
        byte[] request = (command + " " + token + "\n").getBytes(StandardCharsets.US_ASCII);

        try (Socket socket = new Socket()) {
            socket.connect(new InetSocketAddress(host, port), TIMEOUT_MS);
            socket.setSoTimeout(TIMEOUT_MS);
            OutputStream output = socket.getOutputStream();
            output.write(request);
            output.flush();

            String reply = readLine(socket.getInputStream());
            if (command.equals("PLAY") && reply.equals("OFF " + token)) {
                throw new PlaybackDisabled();
            }
            if (!reply.equals(expected + " " + token)) {
                throw new IOException("The server did not return the matching probe reply.");
            }
        }
    }

    private static String readLine(InputStream input) throws IOException {
        ByteArrayOutputStream reply = new ByteArrayOutputStream();
        for (int i = 0; i < 64; i++) {
            int octet = input.read();
            if (octet == '\n') {
                return reply.toString(StandardCharsets.US_ASCII.name());
            }
            if (octet == -1) {
                break;
            }
            reply.write(octet);
        }
        throw new IOException("Missing complete probe reply.");
    }
}
