package com.pilotlight.app.data

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo

class MdnsDiscovery(context: Context) {
    private val nsdManager = context.getSystemService(Context.NSD_SERVICE) as NsdManager
    private val listeners = mutableListOf<NsdManager.DiscoveryListener>()

    fun start(onFound: (DiscoveredDevice) -> Unit) {
        stop()
        val services = listOf(
            "_earshot._tcp." to "earshot",
            "_pilotlight._tcp." to "pilotlight"
        )
        for ((svcType, devType) in services) {
            val listener = object : NsdManager.DiscoveryListener {
                override fun onDiscoveryStarted(regType: String) {}
                override fun onServiceFound(service: NsdServiceInfo) {
                    @Suppress("DEPRECATION")
                    nsdManager.resolveService(service, object : NsdManager.ResolveListener {
                        override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) {}
                        override fun onServiceResolved(serviceInfo: NsdServiceInfo) {
                            @Suppress("DEPRECATION")
                            val host = serviceInfo.host?.hostAddress ?: return
                            onFound(
                                DiscoveredDevice(
                                    name = serviceInfo.serviceName,
                                    host = host,
                                    port = serviceInfo.port.takeIf { it > 0 } ?: 80,
                                    deviceType = devType
                                )
                            )
                        }
                    })
                }
                override fun onServiceLost(service: NsdServiceInfo) {}
                override fun onDiscoveryStopped(serviceType: String) {}
                override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {}
                override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}
            }
            listeners.add(listener)
            runCatching {
                nsdManager.discoverServices(svcType, NsdManager.PROTOCOL_DNS_SD, listener)
            }
        }
    }

    fun stop() {
        listeners.forEach { runCatching { nsdManager.stopServiceDiscovery(it) } }
        listeners.clear()
    }
}
