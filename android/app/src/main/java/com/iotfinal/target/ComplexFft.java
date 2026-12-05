package com.iotfinal.target;

final class ComplexFft {
    private ComplexFft() {}

    static int sizeFor(int samples) {
        return Integer.highestOneBit(2 * samples - 1);
    }

    /** In-place radix-2 transform. Both arrays have the same power-of-two length. */
    static void transform(double[] real, double[] imag, boolean inverse) {
        int length = real.length;
        for (int i = 1, j = 0; i < length; i++) {
            int bit = length >>> 1;
            while ((j & bit) != 0) {
                j ^= bit;
                bit >>>= 1;
            }
            j ^= bit;
            if (i < j) {
                double value = real[i];
                real[i] = real[j];
                real[j] = value;
                value = imag[i];
                imag[i] = imag[j];
                imag[j] = value;
            }
        }
        for (int width = 2; width <= length; width <<= 1) {
            int half = width / 2;
            double step = (inverse ? 2 : -2) * Math.PI / width;
            double stepReal = Math.cos(step);
            double stepImag = Math.sin(step);
            for (int start = 0; start < length; start += width) {
                double unitReal = 1;
                double unitImag = 0;
                for (int j = start; j < start + half; j++) {
                    int right = j + half;
                    double x = unitReal * real[right] - unitImag * imag[right];
                    double y = unitReal * imag[right] + unitImag * real[right];
                    real[right] = real[j] - x;
                    imag[right] = imag[j] - y;
                    real[j] += x;
                    imag[j] += y;
                    double nextReal = unitReal * stepReal - unitImag * stepImag;
                    unitImag = unitReal * stepImag + unitImag * stepReal;
                    unitReal = nextReal;
                }
            }
        }
        if (inverse) {
            for (int i = 0; i < length; i++) {
                real[i] /= length;
                imag[i] /= length;
            }
        }
    }
}
