package com.iotfinal.target;

/** Fixed BeepBeep diagnostic waveforms and normalized matched detection. */
public final class SweepDetector {
    public static final int RATE = 48000;
    public static final int FRAMES = 2400;
    private static final int HOP = 8;
    private static final int STRIDE = 2;
    private static final double MIN_CORRELATION = 0.38;

    public static final class Match {
        public final int frame;
        public final double correlation;
        public final double fractionalOffset;

        Match(int frame, double correlation, double fractionalOffset) {
            this.frame = frame;
            this.correlation = correlation;
            this.fractionalOffset = fractionalOffset;
        }
    }

    private final double[] inPhase = new double[FRAMES / STRIDE];
    private final double[] quadrature = new double[FRAMES / STRIDE];

    public SweepDetector(boolean computer) {
        for (int i = 0; i < inPhase.length; i++) {
            int frame = i * STRIDE;
            if (computer) {
                frame = FRAMES - 1 - frame;
            }
            inPhase[i] = window(frame) * Math.sin(phase(frame));
            quadrature[i] = window(frame) * Math.cos(phase(frame));
        }
        normalize(inPhase);
        normalize(quadrature);
    }

    public static short[] phoneSweep() {
        short[] pcm = new short[FRAMES];
        for (int frame = 0; frame < FRAMES; frame++) {
            pcm[frame] = (short) Math.round(32767 * 0.15 * window(frame) * Math.sin(phase(frame)));
        }
        return pcm;
    }

    /** Search allowed start frames [start, end), with a one-sample refinement. */
    public Match find(short[] samples, int start, int end) {
        int best = -1;
        double peak = MIN_CORRELATION;
        for (int frame = start; frame < end; frame += HOP) {
            double score = score(samples, frame);
            if (score > peak) {
                peak = score;
                best = frame;
            }
        }
        if (best == -1) {
            return null;
        }
        int right = Math.min(end, best + HOP);
        for (int frame = Math.max(start, best - HOP + 1); frame < right; frame++) {
            double score = score(samples, frame);
            if (score > peak) {
                peak = score;
                best = frame;
            }
        }
        double offset = 0;
        if (best > start && best + 1 < end) {
            double before = score(samples, best - 1);
            double after = score(samples, best + 1);
            double curvature = before - 2 * peak + after;
            if (curvature < 0) {
                offset = 0.5 * (before - after) / curvature;
            }
        }
        return new Match(best, peak, offset);
    }

    private double score(short[] samples, int frame) {
        double energy = 0;
        double real = 0;
        double imag = 0;
        for (int i = 0; i < inPhase.length; i++) {
            double sample = samples[frame + i * STRIDE];
            energy += sample * sample;
            real += sample * inPhase[i];
            imag += sample * quadrature[i];
        }
        return energy < inPhase.length * 64
                ? 0 : Math.min(1, Math.sqrt((real * real + imag * imag) / energy));
    }

    private static double phase(int frame) {
        double seconds = (double) frame / RATE;
        return 2 * Math.PI * (2000 * seconds + 40000 * seconds * seconds);
    }

    private static double window(int frame) {
        return 0.5 - 0.5 * Math.cos(2 * Math.PI * frame / (FRAMES - 1));
    }

    private static void normalize(double[] samples) {
        double energy = 0;
        for (double sample : samples) {
            energy += sample * sample;
        }
        double norm = Math.sqrt(energy);
        for (int i = 0; i < samples.length; i++) {
            samples[i] /= norm;
        }
    }
}
