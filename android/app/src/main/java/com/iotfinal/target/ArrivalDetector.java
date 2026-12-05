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
    private final boolean far;
    private final int half;
    private final int smoothRadius;
    private final int searchRadius;
    private double[] templateReal = new double[0];
    private double[] templateImag = new double[0];

    ArrivalDetector(short[] template, int sampleRate, boolean far) {
        this.template = template;
        this.far = far;
        double sum = 0;
        double squares = 0;
        for (short value : template) {
            sum += value;
            squares += (double) value * value;
        }
        templateMean = sum / template.length;
        templateNorm = Math.sqrt(Math.max(0, squares - sum * templateMean));
        half = template.length / 2;
        smoothRadius = Math.max(1, Math.min((int) Math.rint(0.005 * sampleRate), half / 4));
        searchRadius = Math.max(smoothRadius + 2, half / 2);
    }

    Match find(short[] samples, int recorded, int start, int end) {
        if (end <= start || templateNorm == 0) {
            return null;
        }
        return far ? repeated(samples, recorded, start, end) : matched(samples, recorded, start, end, 0.25);
    }

    private Match matched(short[] samples, int recorded, int start, int end, double threshold) {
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

    private Match repeated(short[] samples, int recorded, int start, int end) {
        int candidates = end - start;
        double[] correlation = new double[candidates];
        double[] power = new double[candidates];
        double leftSum = 0;
        double rightSum = 0;
        double leftSquares = 0;
        double rightSquares = 0;
        double products = 0;
        for (int i = start; i < start + half; i++) {
            double a = samples[i], b = samples[i + half];
            leftSum += a;
            rightSum += b;
            leftSquares += a * a;
            rightSquares += b * b;
            products += a * b;
        }
        for (int i = 0; i < candidates; i++) {
            double left = Math.max(leftSquares - leftSum * leftSum / half, 0);
            double right = Math.max(rightSquares - rightSum * rightSum / half, 0);
            double norm = Math.sqrt(left * right);
            power[i] = Math.min(left, right) >= 0.25 * Math.max(left, right) ? norm : 0;
            correlation[i] = norm > 0 ? Math.max(0, Math.min(1, (products - leftSum * rightSum / half) / norm)) : 0;
            if (i + 1 < candidates) {
                double a = samples[start + i], b = samples[start + i + half], c = samples[start + i + 2 * half];
                leftSum += b - a;
                rightSum += c - b;
                leftSquares += b * b - a * a;
                rightSquares += c * c - b * b;
                products += b * c - a * b;
            }
        }

        double running = 0;
        for (int i = -smoothRadius; i <= smoothRadius; i++) {
            running += bounded(correlation, i);
        }
        double[] strength = new double[candidates];
        for (int i = 0; i < candidates; i++) {
            double smoothed = running / (2 * smoothRadius + 1);
            strength[i] = smoothed >= 0.25 ? smoothed * power[i] : 0;
            running += bounded(correlation, i + smoothRadius + 1) - bounded(correlation, i - smoothRadius);
        }

        Match earliest = null;
        double acceptedPower = 0;
        double[] peaks = strength.clone();
        for (int attempt = 0; attempt < 6; attempt++) {
            int peak = -1;
            double best = 0;
            for (int i = 0; i < candidates; i++) {
                if (peaks[i] > best && isPeak(strength, i)) {
                    best = peaks[i];
                    peak = i;
                }
            }
            if (peak < 0 || best < 0.5 * acceptedPower) {
                break;
            }
            int left = peak;
            int right = peak + 1;
            while (left > Math.max(0, peak - searchRadius) && strength[left - 1] > 0) {
                left--;
            }
            while (right < Math.min(candidates, peak + searchRadius + 1) && strength[right] > 0) {
                right++;
            }
            Match match = matched(samples, recorded, start + left, start + right, 0.35);
            if (match != null) {
                acceptedPower = Math.max(acceptedPower, best);
                if (earliest == null || match.position() < earliest.position()) {
                    earliest = match;
                }
            }
            Arrays.fill(peaks, Math.max(0, peak - searchRadius + 1),
                    Math.min(candidates, peak + searchRadius), 0);
        }
        return earliest;
    }

    private static double bounded(double[] values, int index) {
        return values[Math.max(0, Math.min(values.length - 1, index))];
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
