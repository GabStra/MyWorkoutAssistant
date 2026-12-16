package com.gabstra.myworkoutassistant.preview

import androidx.health.connect.client.HealthConnectClient
import java.lang.reflect.Proxy

internal fun previewHealthConnectClient(): HealthConnectClient = Proxy.newProxyInstance(
    HealthConnectClient::class.java.classLoader,
    arrayOf(HealthConnectClient::class.java),
) { proxy, method, args ->
    when (method.name) {
        "equals" -> proxy === args?.firstOrNull()
        "hashCode" -> System.identityHashCode(proxy)
        "toString" -> "PreviewHealthConnectClient"
        else -> error("Unexpected Health Connect access in preview: ${method.name}")
    }
} as HealthConnectClient
