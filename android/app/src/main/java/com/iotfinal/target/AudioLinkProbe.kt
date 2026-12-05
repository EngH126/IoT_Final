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

class AudioLinkProbe(private val context: Context) {
    data class Result(val computer: SweepDetector.Match?, val phone: SweepDetector.Match?)

    fun run(host: String, port: Int, onComputerDetected: () -> Unit): Result =
        exchange(6_000, { TcpProbe.requestPlayback(host, port) }, onComputerDetected = onComputerDetected)

    @SuppressLint("MissingPermission")
    private fun exchange(
        timeoutMs: Long, onRecording: () -> Unit,
        onComputerDetected: () -> Unit
    ): Result {
        val minBuffer = AudioRecord.getMinBufferSize(
            SweepDetector.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT
        )
        check(minBuffer > 0) { "不支持 48 kHz 单声道录音（$minBuffer）" }
        val audio = context.getSystemService(AudioManager::class.java)
        val rawInput = Build.VERSION.SDK_INT >= 24 &&
            audio?.getProperty(AudioManager.PROPERTY_SUPPORT_AUDIO_SOURCE_UNPROCESSED) == "true"
        val recorder = AudioRecord.Builder()
            .setAudioSource(
                if (rawInput) MediaRecorder.AudioSource.UNPROCESSED
                else MediaRecorder.AudioSource.VOICE_RECOGNITION
            )
            .setAudioFormat(format(AudioFormat.CHANNEL_IN_MONO))
            .setBufferSizeInBytes(maxOf(minBuffer, SweepDetector.RATE * 2))
            .build()
        try {
            check(recorder.state == AudioRecord.STATE_INITIALIZED) { "麦克风初始化失败" }
            val sweep = SweepDetector.phoneSweep()
            val speaker = AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).build()
                )
                .setAudioFormat(format(AudioFormat.CHANNEL_OUT_MONO))
                .setBufferSizeInBytes(sweep.size * 2)
                .setTransferMode(AudioTrack.MODE_STATIC)
                .build()
            try {
                val written = speaker.write(sweep, 0, sweep.size, AudioTrack.WRITE_BLOCKING)
                check(written == sweep.size) { "写入手机扫频失败（$written）" }
                recorder.startRecording()
                check(recorder.recordingState == AudioRecord.RECORDSTATE_RECORDING) { "麦克风启动失败" }
                onRecording()
                return recordExchange(recorder, speaker, timeoutMs, onComputerDetected)
            } finally {
                speaker.release()
            }
        } finally {
            recorder.release()
        }
    }

    private fun recordExchange(
        recorder: AudioRecord, speaker: AudioTrack, timeoutMs: Long, onComputerDetected: () -> Unit
    ): Result {
        val pcm = ShortArray((SweepDetector.RATE * 2 * timeoutMs / 1_000).toInt())
        val computerDetector = SweepDetector(true)
        val phoneDetector = SweepDetector(false)
        var deadline = SystemClock.elapsedRealtime() + timeoutMs
        val lookahead = SweepDetector.RATE / 50
        var computer: SweepDetector.Match? = null
        var recorded = 0
        var searchFrom = 0
        while (recorded < pcm.size && SystemClock.elapsedRealtime() < deadline) {
            val count = recorder.read(
                pcm, recorded, minOf(960, pcm.size - recorded), AudioRecord.READ_NON_BLOCKING
            )
            check(count >= 0) { "读取麦克风失败（$count）" }
            if (count == 0) {
                Thread.sleep(5)
                continue
            }
            recorded += count
            val end = recorded - SweepDetector.FRAMES - lookahead + 1
            if (end <= searchFrom) {
                continue
            }
            if (computer == null) {
                val match = computerDetector.find(pcm, searchFrom, end)
                if (match != null) {
                    computer = match
                    searchFrom = match.frame + SweepDetector.FRAMES
                    speaker.play()
                    deadline = SystemClock.elapsedRealtime() + timeoutMs
                    onComputerDetected()
                    continue
                }
            } else {
                val match = phoneDetector.find(pcm, searchFrom, end)
                if (match != null) {
                    return Result(computer, match)
                }
            }
            searchFrom = end
        }
        return Result(computer, null)
    }

    private fun format(channelMask: Int): AudioFormat =
        AudioFormat.Builder()
            .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
            .setSampleRate(SweepDetector.RATE)
            .setChannelMask(channelMask)
            .build()
}
