package com.pilotlight.app.data

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import kotlin.concurrent.thread
import kotlin.math.PI
import kotlin.math.min
import kotlin.math.sin

object TonePlayer {
    private const val SAMPLE_RATE = 22050

    fun playSlot(slot: EarShotSlot) {
        val seq = if (slot.notes.isNotEmpty()) {
            slot.notes
        } else if (slot.targetHz > 0) {
            listOf(EarShotNote(slot.targetHz, maxOf(slot.minPulseMs, 200), 0))
        } else {
            return
        }

        thread(isDaemon = true) {
            val pcm = buildPcm(seq)
            if (pcm.isEmpty()) return@thread
            val bufBytes = pcm.size * 2
            val track = AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build()
                )
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setSampleRate(SAMPLE_RATE)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .build()
                )
                .setTransferMode(AudioTrack.MODE_STATIC)
                .setBufferSizeInBytes(bufBytes)
                .build()
            try {
                track.write(pcm, 0, pcm.size)
                track.play()
                Thread.sleep((pcm.size * 1000L / SAMPLE_RATE) + 120L)
            } finally {
                runCatching { track.stop() }
                runCatching { track.release() }
            }
        }
    }

    internal fun buildPcm(notes: List<EarShotNote>): ShortArray {
        val out = ArrayList<Short>()
        val rampSamples = (SAMPLE_RATE * 0.005).toInt()
        for ((idx, note) in notes.withIndex()) {
            if (idx > 0 && note.gapMs > 0) {
                val gapSamples = (SAMPLE_RATE * min(note.gapMs, 2000) / 1000.0).toInt()
                repeat(gapSamples) { out.add(0) }
            }
            val durSamples = (SAMPLE_RATE * min(maxOf(note.durMs, 60), 3000) / 1000.0).toInt()
            val hz = note.hz.coerceIn(200, 6000).toDouble()
            for (i in 0 until durSamples) {
                var env = 1.0
                if (i < rampSamples) env = i.toDouble() / rampSamples
                else if (i > durSamples - rampSamples) env = (durSamples - i).toDouble() / rampSamples
                val sample = sin(2.0 * PI * hz * i / SAMPLE_RATE) * 0.65 * env * Short.MAX_VALUE
                out.add(sample.toInt().toShort())
            }
        }
        return out.toShortArray()
    }
}
