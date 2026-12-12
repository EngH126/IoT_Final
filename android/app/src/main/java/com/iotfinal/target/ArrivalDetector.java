package com.iotfinal.target;

import java.util.Arrays;

/** Detect an arrival in the same sample coordinate system as the local recording. */
final class ArrivalDetector {
    static final class Match {
        final int frame;
        final double fractionalOffset;
        final double correlation;

        Match(int frame, double fractionalOffset, double correlation) {
            this.frame = frame;
            this.fractionalOffset = fractionalOffset;
            this.correlation = correlation;
        }

        double position() {
            return frame + fractionalOffset;
        }
    }

    private final short[] template;
    private final double templateMean;
    private final double templateNorm;
    private double[] templateReal = new double[0];
    private double[] templateImag = new double[0];

    ArrivalDetector(short[] template) {
        this.template = template;
        double sum = 0;
        double squares = 0;
        for (short value : template) {
            sum += value;
            squares += (double) value * value;
        }
        templateMean = sum / template.length;
        templateNorm = Math.sqrt(Math.max(0, squares - sum * templateMean));
    }

    Match find(short[] samples, int recorded, int start, int end) {
        if (end <= start || templateNorm == 0) {
            return null;
        }
        double threshold = 0.25;
        int first = Math.max(0, start - 1);
        int last = Math.min(recorded - template.length + 1, end + 1);
        int candidates = last - first;
        int count = candidates + template.length - 1;
        int fftLength = ComplexFft.sizeFor(count);
        if (templateReal.length != fftLength) {
            templateReal = new double[fftLength];
            templateImag = new double[fftLength];
            for (int i = 0; i < template.length; i++) {
                templateReal[i] = (template[i] - templateMean) / templateNorm;
            }
            ComplexFft.transform(templateReal, templateImag, false);
        }
        double[] real = new double[fftLength];
        double[] imag = new double[fftLength];
        double[] sums = new double[count + 1];
        double[] squares = new double[count + 1];
        for (int i = 0; i < count; i++) {
            double value = samples[first + i];
            real[i] = value;
            sums[i + 1] = sums[i] + value;
            squares[i + 1] = squares[i] + value * value;
        }
        ComplexFft.transform(real, imag, false);
        // Conjugate the template for correlation, then form the analytic envelope.
        for (int i = 0; i <= fftLength / 2; i++) {
            double scale = i == 0 || i == fftLength / 2 ? 1 : 2;
            double inPhase = real[i] * templateReal[i] + imag[i] * templateImag[i];
            imag[i] = scale * (imag[i] * templateReal[i] - real[i] * templateImag[i]);
            real[i] = scale * inPhase;
        }
        Arrays.fill(real, fftLength / 2 + 1, fftLength, 0);
        Arrays.fill(imag, fftLength / 2 + 1, fftLength, 0);
        ComplexFft.transform(real, imag, true);
        double[] magnitude = new double[candidates];
        double[] scores = new double[candidates];
        for (int i = 0; i < candidates; i++) {
            magnitude[i] = Math.hypot(real[i], imag[i]);
            int right = i + template.length;
            double sum = sums[right] - sums[i];
            double energy = squares[right] - squares[i] - sum * sum / template.length;
            scores[i] = energy > 0 ? magnitude[i] / Math.sqrt(energy) : 0;
        }

        int leftBound = start - first;
        int rightBound = end - first;
        double strongest = 0;
        for (int i = leftBound; i < rightBound; i++) {
            if (scores[i] >= threshold && isPeak(magnitude, i)) {
                strongest = Math.max(strongest, magnitude[i]);
            }
        }
        if (strongest == 0) {
            return null;
        }
        for (int i = leftBound; i < rightBound; i++) {
            if (scores[i] >= threshold && magnitude[i] >= 0.5 * strongest && isPeak(magnitude, i)) {
                double offset = 0;
                if (i > leftBound && i + 1 < rightBound) {
                    double curvature = magnitude[i - 1] - 2 * magnitude[i] + magnitude[i + 1];
                    if (curvature < 0) {
                        offset = 0.5 * (magnitude[i - 1] - magnitude[i + 1]) / curvature;
                    }
                }
                return new Match(first + i, offset, Math.min(1, scores[i]));
            }
        }
        return null;
    }

    private static boolean isPeak(double[] values, int i) {
        return (i == 0 || values[i] >= values[i - 1]) && (i + 1 == values.length || values[i] > values[i + 1]);
    }

    static Double bandSnr(short[] recording, int signalStart, short[] background, int rate, double low, double high) {
        double noise = bandPower(background, 0, background.length, rate, low, high);
        double measured = bandPower(recording, signalStart, background.length, rate, low, high);
        return noise > 0 && measured > noise ? 10 * Math.log10((measured - noise) / noise) : null;
    }

    private static double bandPower(short[] samples, int start, int length, int rate, double low, double high) {
        int bins = ComplexFft.sizeFor(length);
        double[] real = new double[bins];
        double[] imag = new double[bins];
        for (int i = 0; i < length; i++) {
            real[i] = samples[start + i] * (0.5 - 0.5 * Math.cos(2 * Math.PI * i / (length - 1)));
        }
        ComplexFft.transform(real, imag, false);
        double power = 0;
        for (int k = (int) Math.ceil(low * bins / rate); k <= Math.floor(high * bins / rate); k++) {
            power += real[k] * real[k] + imag[k] * imag[k];
        }
        return power;
    }
}
