package com.iotfinal.target

import android.media.AudioRecord
import android.os.SystemClock
import java.util.concurrent.TimeUnit
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock

/** Continuous microphone capture indexed by input samples rather than wall-clock time. */
internal class RangingCapture(
    private val recorder: AudioRecord,
    private val rate: Int,
    historyFrames: Int,
) : AutoCloseable {
    private val lock = ReentrantLock()
    private val updated = lock.newCondition()
    private val ring = ShortArray(historyFrames)
    private var end = 0L
    private var closed = false
    private var failure: RuntimeException? = null
    private val worker = Thread(::collect, "ranging-capture")

    fun start() {
        recorder.startRecording()
        check(recorder.recordingState == AudioRecord.RECORDSTATE_RECORDING) { "麦克风启动失败" }
        worker.start()
    }

    fun mark() = lock.withLock {
        checkCapture()
        end
    }

    /** Wait for part of the requested window, then copy every currently available frame. */
    fun read(
        start: Long,
        output: ShortArray,
        offset: Int,
        minimum: Int,
        deadline: Long,
        cancellation: RangingClient.Cancellation,
    ): Int = lock.withLock {
        while (end < start + minimum) {
            checkCapture()
            val remaining = deadline - SystemClock.elapsedRealtime()
            if (cancellation.requested() || remaining <= 0) return 0
            updated.await(minOf(remaining, 10), TimeUnit.MILLISECONDS)
        }
        checkCapture()
        check(start >= end - ring.size) { "麦克风采样处理中断，请缩短扫频或降低采样率" }
        val count = minOf(end - start, (output.size - offset).toLong()).toInt()
        val pos = (start % ring.size).toInt()
        val tail = minOf(count, ring.size - pos)
        ring.copyInto(output, offset, pos, pos + tail)
        ring.copyInto(output, offset + tail, 0, count - tail)
        count
    }

    private fun checkCapture() {
        failure?.let { throw it }
        check(!closed) { "麦克风已关闭" }
    }

    private fun collect() {
        try {
            val block = ShortArray(maxOf(1, rate / 200))
            while (!lock.withLock { closed }) {
                val count = recorder.read(block, 0, block.size, AudioRecord.READ_BLOCKING)
                lock.withLock {
                    if (closed) return
                    check(count >= 0) { "读取麦克风失败（$count）" }
                    val pos = (end % ring.size).toInt()
                    val tail = minOf(count, ring.size - pos)
                    block.copyInto(ring, pos, 0, tail)
                    block.copyInto(ring, 0, tail, count)
                    end += count
                    updated.signalAll()
                }
            }
        } catch (error: RuntimeException) {
            lock.withLock {
                if (!closed) failure = error
                updated.signalAll()
            }
        }
    }

    override fun close() {
        lock.withLock {
            closed = true
            updated.signalAll()
        }
        try {
            if (recorder.recordingState == AudioRecord.RECORDSTATE_RECORDING) recorder.stop()
        } finally {
            try {
                worker.join()
            } finally {
                recorder.release()
            }
        }
    }
}
