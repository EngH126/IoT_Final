package com.iotfinal.target

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.os.Build
import android.os.SystemClock
import kotlin.math.ceil

/** Keep the microphone and prepared reply tracks open for the active session. */
internal class RangingAudio private constructor(
    private val profile: RangingProfile,
    private val capture: RangingCapture,
    private val reply: AudioTrack,
    private val pilotReply: AudioTrack?,
) : RangingClient.RoundAudio {
    private val rate = profile.sampleRate
    private val signalFrames = profile.reply.size
    private val lookahead = maxOf(1, rate / 50)
    private val batch = maxOf(1, rate / 100)
    private val anchorDetector = ArrivalDetector(profile.anchor)
    private val selfDetector = ArrivalDetector(profile.reply)
    private val background = ShortArray(signalFrames)
    private val pcm = ShortArray(bufferFrames(profile))

    override fun measure(
        armed: RangingClient.Armed,
        pilot: Boolean,
        cancellation: RangingClient.Cancellation,
    ): RangingClient.AudioMeasurement {
        val start = capture.mark()
        val noiseFrames = capture.read(start - signalFrames, background, 0, signalFrames, now(), cancellation)
        armed.send()
        var deadline = now() + profile.detectionTimeoutMs
        var recorded = 0
        var searchFrom = 0
        var anchor: ArrivalDetector.Match? = null
        var snr: Double? = null

        while (!cancellation.requested() && now() < deadline) {
            val available = pcm.size - recorded
            if (available == 0) break
            val count = capture.read(
                start + recorded, pcm, recorded, minOf(batch, available), deadline, cancellation,
            )
            if (count == 0) break
            recorded += count
            val end = recorded - signalFrames - lookahead + 1
            if (end <= searchFrom) continue

            val first = anchor
            if (first == null) {
                val match = anchorDetector.find(pcm, recorded, searchFrom, end)
                if (match != null) {
                    anchor = match
                    // Trigger A's reply from the detected B chirp, not from a TCP timestamp.
                    play(if (pilot) checkNotNull(pilotReply) else reply)
                    deadline = now() + profile.detectionTimeoutMs
                    searchFrom = match.frame + signalFrames
                    if (noiseFrames == signalFrames) {
                        snr = ArrivalDetector.bandSnr(pcm, match.frame, background, rate, profile.startHz, profile.endHz)
                    }
                    continue
                }
            } else {
                val match = selfDetector.find(pcm, recorded, searchFrom, end)
                if (match != null) {
                    return RangingClient.AudioMeasurement(match.position() - first.position(), snr, "detected_both")
                }
            }
            searchFrom = end
        }
        val status = when {
            cancellation.requested() -> "cancelled"
            anchor == null -> "computer_missed"
            else -> "self_missed"
        }
        return RangingClient.AudioMeasurement(null, snr, status)
    }

    override fun stopPilot() {
        if (pilotReply?.playState == AudioTrack.PLAYSTATE_PLAYING) pilotReply.pause()
    }

    override fun close() {
        try {
            capture.close()
        } finally {
            pilotReply?.release()
            reply.release()
        }
    }

    private fun play(track: AudioTrack) {
        if (track.playState == AudioTrack.PLAYSTATE_PLAYING) track.pause()
        check(track.reloadStaticData() == AudioTrack.SUCCESS) { "重置手机扬声器缓冲区失败" }
        track.play()
    }

    companion object {
        @SuppressLint("MissingPermission")
        fun open(context: Context, profile: RangingProfile): RangingAudio {
            val rate = profile.sampleRate
            val minimum = AudioRecord.getMinBufferSize(
                rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT,
            )
            require(minimum > 0) { "手机不支持以 $rate Hz 录音，请在锚节点调整采样率" }
            val manager = context.getSystemService(AudioManager::class.java)
            val raw = Build.VERSION.SDK_INT >= 24 &&
                manager?.getProperty(AudioManager.PROPERTY_SUPPORT_AUDIO_SOURCE_UNPROCESSED) == "true"
            val recorder = AudioRecord.Builder()
                .setAudioSource(if (raw) MediaRecorder.AudioSource.UNPROCESSED else MediaRecorder.AudioSource.VOICE_RECOGNITION)
                .setAudioFormat(format(rate, AudioFormat.CHANNEL_IN_MONO))
                .setBufferSizeInBytes(maxOf(minimum, rate / 4))
                .build()

            val history = maxOf(2 * rate, 2 * profile.reply.size)
            val capture = RangingCapture(recorder, rate, history)
            var reply: AudioTrack? = null
            var pilot: AudioTrack? = null
            try {
                check(recorder.state == AudioRecord.STATE_INITIALIZED) { "手机麦克风初始化失败（$rate Hz）" }
                reply = track(rate, profile.reply)
                pilot = profile.pilot?.let { track(rate, profile.reply + it) }
                capture.start()
                val warmup = maxOf(profile.reply.size, rate * 15 / 100)
                val lastFrame = capture.read(0, ShortArray(warmup), 0, warmup, now() + 2_000) { false }
                check(lastFrame == warmup) { "麦克风未能及时提供录音数据" }
                return RangingAudio(profile, capture, reply, pilot)
            } catch (error: Exception) {
                try {
                    capture.close()
                } finally {
                    pilot?.release()
                    reply?.release()
                }
                throw error
            }
        }

        private fun track(rate: Int, wave: ShortArray): AudioTrack {
            val output = AudioTrack.Builder()
                .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).build())
                .setAudioFormat(format(rate, AudioFormat.CHANNEL_OUT_MONO))
                .setBufferSizeInBytes(wave.size * Short.SIZE_BYTES)
                .setTransferMode(AudioTrack.MODE_STATIC)
                .build()
            try {
                val written = output.write(wave, 0, wave.size, AudioTrack.WRITE_BLOCKING)
                check(written == wave.size && output.state == AudioTrack.STATE_INITIALIZED) {
                    "手机扬声器无法加载 $rate Hz 的测距信号（$written）"
                }
                return output
            } catch (error: RuntimeException) {
                output.release()
                throw error
            }
        }

        private fun bufferFrames(profile: RangingProfile): Int {
            val seconds = 2 * profile.detectionTimeoutMs / 1000.0 + 0.1
            val frames = ceil(profile.sampleRate * seconds) + profile.reply.size * 2
            require(frames in 1.0..Int.MAX_VALUE.toDouble()) { "测距缓存长度无效" }
            return frames.toInt()
        }

        private fun format(rate: Int, channel: Int) = AudioFormat.Builder()
            .setSampleRate(rate)
            .setChannelMask(channel)
            .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
            .build()

        private fun now() = SystemClock.elapsedRealtime()
    }
}
