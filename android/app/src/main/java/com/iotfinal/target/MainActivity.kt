package com.iotfinal.target

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.view.View
import android.view.WindowInsets
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import java.io.IOException
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private enum class Action { TCP, AUDIO, RANGING }

    private val network = Executors.newSingleThreadExecutor()
    private lateinit var hostInput: EditText
    private lateinit var portInput: EditText
    private lateinit var testButton: Button
    private lateinit var audioButton: Button
    private lateinit var rangeButton: Button
    private lateinit var stopButton: Button
    private lateinit var status: TextView
    private lateinit var distance: TextView
    private lateinit var profileLabel: TextView
    private var ranging: RangingClient? = null
    private var pendingPermission = Action.AUDIO

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_probe)
        if (Build.VERSION.SDK_INT >= 35) {
            findViewById<View>(R.id.screen).setOnApplyWindowInsetsListener { view, insets ->
                val safeArea = insets.getInsets(
                    WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout()
                )
                view.setPadding(safeArea.left, safeArea.top, safeArea.right, safeArea.bottom)
                insets
            }
        }
        hostInput = findViewById(R.id.host)
        portInput = findViewById(R.id.port)
        testButton = findViewById(R.id.test_connection)
        audioButton = findViewById(R.id.test_audio)
        rangeButton = findViewById(R.id.start_ranging)
        stopButton = findViewById(R.id.stop_ranging)
        status = findViewById(R.id.status)
        distance = findViewById(R.id.distance)
        profileLabel = findViewById(R.id.ranging_profile)
        testButton.setOnClickListener { start(Action.TCP) }
        audioButton.setOnClickListener { start(Action.AUDIO) }
        rangeButton.setOnClickListener { start(Action.RANGING) }
        stopButton.setOnClickListener {
            ranging?.requestStop()
            stopButton.isEnabled = false
            status.setText(R.string.range_stopping)
        }
    }

    private fun start(action: Action) {
        if (action != Action.TCP &&
            checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED
        ) {
            pendingPermission = action
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), AUDIO_PERMISSION)
        } else {
            runAction(action)
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int, permissions: Array<out String>, grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == AUDIO_PERMISSION) {
            if (grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) {
                runAction(pendingPermission)
            } else {
                status.setText(R.string.mic_denied)
            }
        }
    }

    private fun runAction(action: Action) {
        val host = hostInput.text.toString().trim()
        val octets = host.split('.')
        if (octets.size != 4 || octets.any {
                !it.matches(Regex("[0-9]{1,3}")) || it.toInt() !in 0..255
            } || host == "0.0.0.0"
        ) {
            hostInput.error = getString(R.string.invalid_host)
            return
        }

        val port = portInput.text.toString().trim().toIntOrNull()
        if (port == null || port !in 1..65535) {
            portInput.error = getString(R.string.invalid_port)
            return
        }

        testButton.isEnabled = false
        audioButton.isEnabled = false
        rangeButton.isEnabled = false
        val session = if (action == Action.RANGING) RangingClient() else null
        ranging = session
        stopButton.isEnabled = session != null
        distance.visibility = if (session == null) View.GONE else View.VISIBLE
        profileLabel.visibility = View.GONE
        distance.setText(R.string.range_placeholder)
        status.setText(if (action == Action.AUDIO) R.string.audio_listening else R.string.connecting)
        network.execute {
            val message = try {
                when (action) {
                    Action.TCP -> getString(R.string.connected, TcpProbe.roundTrip(host, port))
                    Action.AUDIO -> testAudio(host, port)
                    Action.RANGING -> range(checkNotNull(session), host, port)
                }
            } catch (error: RangingClient.Rejected) {
                getString(R.string.range_rejected, error.message ?: "")
            } catch (_: TcpProbe.PlaybackDisabled) {
                getString(R.string.audio_disabled)
            } catch (_: SocketTimeoutException) {
                getString(R.string.connection_timeout)
            } catch (_: ConnectException) {
                getString(R.string.connection_refused)
            } catch (_: SecurityException) {
                getString(if (action == Action.TCP) R.string.connection_denied else R.string.mic_denied)
            } catch (error: IOException) {
                if (session == null) getString(R.string.connection_failed)
                else getString(R.string.range_error, error.localizedMessage ?: "")
            } catch (_: InterruptedException) {
                return@execute
            } catch (error: RuntimeException) {
                val messageId = if (session == null) R.string.audio_error else R.string.range_error
                getString(messageId, error.localizedMessage ?: error.javaClass.simpleName)
            }
            runOnUiThread {
                if (!isDestroyed && !isFinishing) {
                    status.text = message
                    testButton.isEnabled = true
                    audioButton.isEnabled = true
                    rangeButton.isEnabled = true
                    stopButton.isEnabled = false
                    ranging = null
                }
            }
        }
    }

    private fun range(session: RangingClient, host: String, port: Int): String {
        session.run(host, port, { RangingAudio.open(this, it) }, object : RangingClient.Listener {
            override fun onReady(profile: RangingProfile) {
                showRanging {
                    val mode = when {
                        profile.tracking -> R.string.range_mode_phase
                        profile.pipelined -> R.string.range_mode_pipeline
                        else -> R.string.range_mode_serial
                    }
                    profileLabel.text = getString(R.string.range_profile, profile.method, getString(mode), profile.sampleRate)
                    profileLabel.visibility = View.VISIBLE
                    if (stopButton.isEnabled) {
                        status.setText(if (profile.tracking) R.string.range_calibrating else R.string.range_waiting)
                    }
                }
            }

            override fun onPhaseState(state: String, reason: String) {
                showRanging {
                    if (stopButton.isEnabled) {
                        status.setText(if (state == "tracking") R.string.range_tracking else R.string.range_reacquiring)
                    }
                }
            }

            override fun onResult(reading: Int, distanceMeters: Double?, source: String, reason: String, audioStatus: String) {
                showRanging {
                    if (distanceMeters != null) {
                        distance.text = getString(R.string.range_distance, distanceMeters)
                    }
                    if (!stopButton.isEnabled) {
                        return@showRanging
                    }
                    if (distanceMeters != null) {
                        status.text = getString(
                            if (source == "phase") R.string.range_phase_reading else R.string.range_round, reading,
                        )
                    } else if (reason == "calibrating" || source == "phase") {
                        status.setText(if (source == "phase") R.string.range_reacquiring else R.string.range_calibrating)
                    } else {
                        val description = when {
                            audioStatus == "computer_missed" -> R.string.range_computer_missing
                            audioStatus == "self_missed" -> R.string.range_phone_self_missed
                            reason == "anchor_no_detection" -> R.string.range_anchor_missed
                            reason == "target_no_detection" -> R.string.range_target_missed
                            reason == "both_no_detection" -> R.string.range_both_missed
                            else -> R.string.range_invalid
                        }
                        status.text = getString(R.string.range_invalid_round, reading, getString(description))
                    }
                }
            }
        })
        return getString(R.string.range_finished)
    }

    private fun showRanging(update: () -> Unit) {
        runOnUiThread {
            if (!isDestroyed && !isFinishing && ranging != null) {
                update()
            }
        }
    }

    private fun testAudio(host: String, port: Int): String {
        val result = AudioLinkProbe(this).run(host, port) {
            runOnUiThread {
                if (!isDestroyed && !isFinishing) {
                    status.setText(R.string.audio_replying)
                }
            }
        }
        val computer = result.computer ?: return getString(R.string.audio_computer_missing)
        val phone = result.phone ?: return getString(R.string.audio_phone_missing, computer.correlation)
        return getString(R.string.audio_success, computer.correlation, phone.correlation)
    }

    override fun onDestroy() {
        val session = ranging
        if (session == null) {
            network.shutdownNow()
        } else {
            session.requestStop()
            network.shutdown()
        }
        super.onDestroy()
    }

    private companion object {
        const val AUDIO_PERMISSION = 1
    }
}
